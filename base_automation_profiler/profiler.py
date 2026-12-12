# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import functools
import logging
import random
import re
import threading
import time
import urllib.parse
import uuid

import psycopg2.errors

from odoo import SUPERUSER_ID, api, fields
from odoo.modules import module as odoo_module

_logger = logging.getLogger(__name__)

WRITE_TRIES = 5
# two writers that add rows to the same session at once: the second one tries again
WRITE_RETRY_ERRORS = (
    psycopg2.errors.LockNotAvailable,
    psycopg2.errors.SerializationFailure,
    psycopg2.errors.DeadlockDetected,
)
# a long hex, UUID or mixed-case path segment with a digit is an access token, not a route name
TOKEN_SEGMENT = re.compile(r'(?<=/)(?:[0-9a-fA-F-]{32,}|(?=[^/]*[A-Z])(?=[^/]*[a-z])(?=[^/]*\d)[\w-]{24,})(?=/|$)')


class ProfilerNode:
    """One rule and action at one place of a call chain, merged over its repeated calls.
    It holds plain values only, so it can outlive its cursor and its environment."""

    __slots__ = (
        'action_id',
        'automation_id',
        'call_count',
        'children',
        'cron_id',
        'duration',
        'entry_point',
        'first_start',
        'is_multi',
        'max_call',
        'model',
        'parent',
        'queries',
        'record_ids',
        'scope_owned',
        'session_id',
        'status',
        'trace_key',
        'trigger',
        'user_id',
        'wall_start',
    )

    def __init__(self, parent, automation_id, action_id, trigger, model, is_multi, session_id):
        self.parent = parent
        self.children = {}
        self.automation_id = automation_id
        self.action_id = action_id
        self.trigger = trigger
        self.model = model
        self.is_multi = is_multi
        self.session_id = session_id
        self.record_ids = set()
        self.call_count = 0
        self.duration = 0.0
        self.max_call = 0.0
        self.queries = 0
        self.status = 'done'
        self.first_start = None
        self.wall_start = None
        self.user_id = parent.user_id if parent else False
        self.entry_point = ''
        self.cron_id = False
        self.trace_key = parent.trace_key if parent else ''
        self.scope_owned = False

    def iter_tree(self):
        """Yield this node and every node below it, parents before children."""
        yield self
        for child in self.children.values():
            yield from child.iter_tree()


def _state(env):
    """Return the capture state of the cursor, kept across commits of the same cursor."""
    state = env.cr.cache.get('automation_profiler')
    if state is None:
        state = env.cr.cache['automation_profiler'] = {'stack': [], 'scopes': [], 'broken': False, 'budget': None}
    return state


def capture_session(env):
    """Return the session id to capture for, 0 inside a test budget block, or None when capture is off."""
    if env.context.get('automation_profiler_skip'):
        return None
    state = env.cr.cache.get('automation_profiler')
    if state is not None:
        if state['broken']:
            return None
        if state['budget'] is not None:
            return 0
    params = env['ir.config_parameter'].sudo()  # sudo: business users run rules but cannot read parameters
    active_until = params.get_param('base_automation_profiler.active_until')
    if not active_until or active_until <= fields.Datetime.to_string(fields.Datetime.now()):
        return None
    return param_int(params, 'base_automation_profiler.session_id') or None


def _disable(env):
    """Stop capture for the rest of the transaction after an error of the profiler itself."""
    try:
        state = _state(env)
        state['broken'] = True
        state['stack'].clear()
        state['scopes'].clear()
        _transaction_buffer(env, state)
    except Exception:  # the business call must go on, whatever happens here
        _logger.warning('Automation profiler: cannot reset the capture state', exc_info=True)


def param_int(params, key, default=0):
    """Return a system parameter as an integer, or ``default`` when it is unset or not a number."""
    try:
        return int(params.get_param(key) or default)
    except ValueError:
        return default


def open_scope(automation, trigger=None):
    """Push a rule scope when capture is on; return the scope, or None.
    Without ``trigger`` the trigger of the rule is used, read only when capture is on."""
    env = automation.env
    try:
        session_id = capture_session(env)
        if session_id is None or len(automation) != 1:
            return None
        state = _state(env)
        scope = {
            'automation_id': automation.id,
            'trigger': (automation.trigger if trigger is None else trigger) or '',
            'depth': len(state['stack']),
            'nodes': {},
            'session_id': session_id,
        }
        state['scopes'].append(scope)
        return scope
    except Exception:  # the profiler never changes what the rule does
        _logger.warning('Automation profiler: capture error, this transaction is not profiled', exc_info=True)
        _disable(env)
        return None


def close_scope(env, scope):
    """Pop a rule scope and hand its finished top nodes to the writer."""
    try:
        state = _state(env)
        scopes = state['scopes']
        if scopes and scopes[-1] is scope:
            scopes.pop()
        for node in scope['nodes'].values():
            _finish_top(env, state, node)
    except Exception:  # the profiler never changes what the rule does
        _logger.warning('Automation profiler: capture error, this transaction is not profiled', exc_info=True)
        _disable(env)


def _cron_id(env):
    """Return the id of the scheduled action of the context, or 0 when it is missing or not an id."""
    cron_id = env.context.get('cron_id')
    return cron_id if isinstance(cron_id, int) and not isinstance(cron_id, bool) and cron_id > 0 else 0


def _entry_point(env, node):
    """Store where the chain started: a scheduled action, a URL path without query string or token, or other."""
    cron_id = _cron_id(env)
    if cron_id:
        node.cron_id = cron_id
        node.entry_point = 'cron'
        return
    url = getattr(threading.current_thread(), 'url', '')
    node.entry_point = TOKEN_SEGMENT.sub('<token>', urllib.parse.urlsplit(url).path) if url else 'other'


def _new_top_node(env, automation_id, action, trigger, model, session_id):
    """Create the first node of a chain."""
    node = ProfilerNode(None, automation_id, action.id, trigger, model, action.state == 'multi', session_id)
    node.user_id = env.uid
    node.trace_key = uuid.uuid4().hex
    _entry_point(env, node)
    return node


def _context_records(action):
    """Return the records a server action runs on, from its call context, without a query."""
    context = action.env.context
    model = context.get('active_model')
    if model not in action.env:
        model = action.model_name
    ids = context.get('active_ids') or ([context['active_id']] if context.get('active_id') else [])
    return action.env[model].browse(ids)


def enter_action(action):
    """Open the node of one server action call; return a token for exit_action, or None."""
    env = action.env
    try:
        session_id = capture_session(env)
        if session_id is None:
            return None
        records = _context_records(action)
        state = _state(env)
        stack = state['stack']
        scopes = state['scopes']
        parent = stack[-1] if stack else None
        scope = scopes[-1] if scopes and scopes[-1]['depth'] == len(stack) else None
        context = env.context
        parent_is_multi = bool(parent and parent.is_multi)
        if scope:
            automation_id = scope['automation_id']
            trigger = scope['trigger']
        else:
            automation_id = action.base_automation_id.id or (parent.automation_id if parent_is_multi else False)
            if context.get('onchange_self'):
                trigger = 'on_change'
            elif parent_is_multi:
                trigger = 'child'
            elif _cron_id(env) and not parent:
                trigger = 'cron'
            else:
                trigger = 'action'
        model = records._name
        if parent:
            key = (automation_id, action.id, trigger)
            node = parent.children.get(key)
            if node is None:
                node = ProfilerNode(parent, automation_id, action.id, trigger, model, action.state == 'multi', 0)
                parent.children[key] = node
        elif scope:
            node = scope['nodes'].get(action.id)
            if node is None:
                node = _new_top_node(env, automation_id, action, trigger, model, scope['session_id'])
                node.scope_owned = True
                scope['nodes'][action.id] = node
        else:
            node = _new_top_node(env, automation_id, action, trigger, model, session_id)
        node.record_ids.update(rid for rid in records._ids if isinstance(rid, int))
        stack.append(node)
        start = time.perf_counter()
        if node.first_start is None:
            node.first_start = start
            node.wall_start = time.time()
        return node, start, env.cr.sql_log_count
    except Exception:  # the profiler never changes what the action does
        _logger.warning('Automation profiler: capture error, this transaction is not profiled', exc_info=True)
        _disable(env)
        return None


def exit_action(env, token, failed):
    """Close the node of one server action call and add its time and queries."""
    try:
        node, start, queries_before = token
        elapsed = time.perf_counter() - start
        node.queries += env.cr.sql_log_count - queries_before
        node.duration += elapsed
        node.max_call = max(node.max_call, elapsed)
        node.call_count += 1
        if failed:
            node.status = 'failed'
        state = _state(env)
        stack = state['stack']
        if stack and stack[-1] is node:
            stack.pop()
        if node.parent is None and not node.scope_owned:
            _finish_top(env, state, node)
    except Exception:  # the profiler never changes what the action does
        _logger.warning('Automation profiler: capture error, this transaction is not profiled', exc_info=True)
        _disable(env)


def _finish_top(env, state, node):
    """Queue a finished chain for the writer, or for the open test budget block."""
    if not node.call_count:
        return
    if node.session_id == 0:
        if state['budget'] is not None:
            state['budget'].append(node)
        return
    _transaction_buffer(env, state).append(node)


def _transaction_buffer(env, state):
    """Return the chains of the current transaction, registering the writer once per transaction."""
    cr = env.cr
    buffer = cr.postcommit.data.get('automation_profiler.chains')
    if buffer is None:
        buffer = cr.postcommit.data['automation_profiler.chains'] = []
        test_cr = cr if odoo_module.current_test else None
        cr.postcommit.add(functools.partial(write_chains, env.registry, buffer, False, test_cr, state))
        cr.postrollback.add(functools.partial(write_chains, env.registry, buffer, True, test_cr, state))
    return buffer


def write_chains(registry, chains, rolled_back, test_cr, state):
    """Write the chains of one ended transaction on a second cursor; never raise.
    In test mode the rows go on the test cursor, so they stay inside the test transaction."""
    state['broken'] = False
    if not chains:
        return
    batch = list(chains)
    chains.clear()
    context = {'automation_profiler_skip': True}
    try:
        if test_cr is not None:
            with test_cr.savepoint():
                env = api.Environment(test_cr, SUPERUSER_ID, context)
                env['automation.profiler.log']._profiler_write_chains(batch, rolled_back)
        else:
            _write_on_new_cursor(registry, batch, rolled_back, context)
    except Exception:  # the business transaction has ended; a lost batch must not raise there
        sessions = sorted({node.session_id for node in batch})
        _logger.warning('Automation profiler: %s chains of session %s not written', len(batch), sessions,
                        exc_info=True)


def _write_on_new_cursor(registry, chains, rolled_back, context):
    """Write the chains on a cursor of their own.
    Try again when a parallel writer changed the same session row first."""
    for tryno in range(1, WRITE_TRIES + 1):
        try:
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, context)
                env['automation.profiler.log']._profiler_write_chains(chains, rolled_back)
            return
        except WRITE_RETRY_ERRORS:
            if tryno == WRITE_TRIES:
                raise
            time.sleep(random.uniform(0.0, 0.1 * 2 ** tryno))


def start_budget(env):
    """Collect the chains of a test block in memory, without a window and without rows."""
    state = _state(env)
    if state['budget'] is not None:
        msg = 'An automation budget block is already open.'
        raise ValueError(msg)
    state['budget'] = []


def stop_budget(env):
    """Close the test budget block and return its chains."""
    state = _state(env)
    chains = state['budget'] or []
    state['budget'] = None
    return chains
