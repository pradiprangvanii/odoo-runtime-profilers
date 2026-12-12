# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from datetime import UTC, datetime, timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL
from odoo.tools.constants import GC_UNLINK_LIMIT


class AutomationProfilerLog(models.Model):
    _name = 'automation.profiler.log'
    _description = 'Automation Profiler Log'
    _explanation = (
        'One row per node of a call tree recorded during a profiling window: one automation rule and server action '
        'at one place of a chain, merged over its repeated calls. Written after the business transaction ends and '
        'removed by the daily clean-up after the retention period.'
    )
    _order = 'execution_datetime desc, id desc'
    _rec_name = 'action_name'
    _log_access = False

    _call_depth_check = models.Constraint('CHECK(call_depth >= 1)', 'The call depth starts at 1.')
    _chain_depth_check = models.Constraint(
        'CHECK(chain_depth >= call_depth)',
        'The chain depth cannot be below the call depth.',
    )
    _record_count_check = models.Constraint('CHECK(record_count >= 0)', 'The record count cannot be negative.')
    _call_count_check = models.Constraint('CHECK(call_count >= 1)', 'A row stands for at least one call.')
    _session_time_idx = models.Index('(session_id, execution_datetime)')

    session_id = fields.Many2one(
        'automation.profiler.session',
        string='Session',
        required=True,
        readonly=True,
        index=True,
        ondelete='cascade',
    )
    trace_key = fields.Char(string='Chain', required=True, readonly=True, index=True, groups='base.group_system')
    parent_id = fields.Many2one(
        'automation.profiler.log',
        string='Called By',
        readonly=True,
        index='btree_not_null',
        ondelete='cascade',
    )
    child_ids = fields.One2many('automation.profiler.log', 'parent_id', string='Called Actions')
    call_depth = fields.Integer(readonly=True, default=1)
    chain_depth = fields.Integer(readonly=True, default=1)
    is_recursive = fields.Boolean(string='Recursive', readonly=True)
    automation_id = fields.Many2one(
        'base.automation',
        string='Automation Rule',
        readonly=True,
        index='btree_not_null',
        ondelete='set null',
    )
    server_action_id = fields.Many2one(
        'ir.actions.server',
        string='Server Action',
        readonly=True,
        index='btree_not_null',
        ondelete='set null',
    )
    automation_name = fields.Char(string='Rule', readonly=True)
    action_name = fields.Char(string='Action', readonly=True)
    origin_type = fields.Selection(
        [('studio', 'Studio'), ('module', 'Module'), ('manual', 'Manual')],
        string='Origin',
        readonly=True,
    )
    origin_module = fields.Char(readonly=True)
    trigger = fields.Char(readonly=True)
    trigger_model = fields.Char(string='Model', readonly=True, index=True)
    action_kind = fields.Selection(
        [
            ('python', 'Python Code'),
            ('update', 'Update Record'),
            ('create', 'Create Record'),
            ('duplicate', 'Duplicate Record'),
            ('multi', 'Multi Actions'),
            ('webhook', 'Webhook'),
            ('message', 'Message or Activity'),
            ('ai_agent', 'AI Agent'),
            ('ai_update', 'AI Update'),
            ('other', 'Other'),
        ],
        string='Kind',
        required=True,
        readonly=True,
        default='other',
    )
    record_count = fields.Integer(string='Records', readonly=True)
    call_count = fields.Integer(string='Calls', readonly=True, default=1)
    duration_ms = fields.Float(string='Time (ms)', readonly=True, digits=(16, 2))
    self_duration_ms = fields.Float(string='Own Time (ms)', readonly=True, digits=(16, 2))
    max_call_ms = fields.Float(string='Longest Call (ms)', readonly=True, digits=(16, 2), aggregator='max')
    sql_query_count = fields.Integer(string='Queries', readonly=True)
    self_sql_query_count = fields.Integer(string='Own Queries', readonly=True)
    is_slow = fields.Boolean(string='Slow', readonly=True)
    status = fields.Selection(
        [('done', 'Done'), ('failed', 'Failed'), ('rolled_back', 'Rolled Back')],
        required=True,
        readonly=True,
        default='done',
        help='A run inside a savepoint that rolled back while its transaction committed still shows Done.',
    )
    user_id = fields.Many2one('res.users', string='User', readonly=True, ondelete='set null')
    entry_point = fields.Char(readonly=True, help='Where the chain started: a URL path, a scheduled action or other.')
    execution_datetime = fields.Datetime(string='Started', required=True, readonly=True, index=True)
    start_offset_ms = fields.Float(string='Start Offset (ms)', readonly=True, digits=(16, 2), aggregator=None)
    note = fields.Char(readonly=True)

    @api.model
    def _profiler_action_kind(self, state, evaluation_type='', has_agent=False) -> str:
        """Map a server action type to the kind shown in the analysis."""
        if has_agent or state == 'ai':
            return 'ai_agent'
        if state == 'object_write':
            return 'ai_update' if evaluation_type == 'ai_computed' else 'update'
        kinds = {
            'code': 'python',
            'object_create': 'create',
            'object_copy': 'duplicate',
            'multi': 'multi',
            'webhook': 'webhook',
            'mail_post': 'message',
            'followers': 'message',
            'remove_followers': 'message',
            'next_activity': 'message',
            'sms': 'message',
            'whatsapp': 'message',
        }
        return kinds.get(state, 'other')

    @api.model
    def _profiler_origin(self, module) -> tuple:
        """Return the origin type and module of a rule from the module of its external ID."""
        if module == 'studio_customization':
            return 'studio', module
        if not module or module == '__export__':
            return 'manual', False
        return 'module', module

    def _profiler_read_names(self, model_name, ids, field_names) -> dict:
        """Return ``{id: values}`` for the existing records, with only the fields this database has."""
        model = self.env[model_name].with_context(active_test=False)
        field_names = [name for name in field_names if name in model._fields]
        records = model.browse(ids).exists()
        return {values['id']: values for values in records.read(field_names, load=None)}

    def _profiler_xmlid_modules(self, automation_ids, action_ids) -> dict:
        """Return ``{(model, res_id): module}`` for the external IDs of rules and actions."""
        rows = self.env['ir.model.data'].search_read(
            [('model', 'in', ['base.automation', 'ir.actions.server']), ('res_id', 'in', automation_ids + action_ids)],
            ['model', 'res_id', 'module'],
        )
        modules = {}
        for row in rows:
            if row['model'] == 'base.automation' and row['res_id'] not in automation_ids:
                continue
            if row['model'] == 'ir.actions.server' and row['res_id'] not in action_ids:
                continue
            modules.setdefault((row['model'], row['res_id']), row['module'])
        return modules

    @api.model
    def _profiler_write_chains(self, chains, rolled_back) -> None:
        """Turn captured chains into log rows, depth by depth, and update the session row counters."""
        sessions = self.env['automation.profiler.session'].browse({node.session_id for node in chains}).exists()
        chains = [node for node in chains if node.session_id in sessions.ids]
        if not chains:
            return
        nodes = [node for chain in chains for node in chain.iter_tree()]
        automation_ids = sorted({node.automation_id for node in nodes if node.automation_id})
        action_ids = sorted({node.action_id for node in nodes})
        automations = self._profiler_read_names(
            'base.automation', automation_ids, ['name', 'trigger', 'ai_agent_id'],
        )
        actions = self._profiler_read_names('ir.actions.server', action_ids, ['name', 'state', 'evaluation_type'])
        modules = self._profiler_xmlid_modules(automation_ids, action_ids)
        crons = self._profiler_read_names('ir.cron', sorted({node.cron_id for node in chains if node.cron_id}),
                                          ['cron_name'])
        user_ids = set(self.env['res.users'].browse({node.user_id for node in chains if node.user_id}).exists().ids)
        threshold = self.env['ir.config_parameter'].get_int('base_automation_profiler.slow_threshold_ms', 250)
        agent_note = self.env._('The AI agent runs after the save; this row measures only the queuing of its job.')
        vals_by_node = {}
        for chain in chains:
            chain_nodes = list(chain.iter_tree())
            depths = {}
            for node in chain_nodes:
                depths[node] = depths[node.parent] + 1 if node.parent else 1
            chain_depth = max(depths.values())
            for node in chain_nodes:
                automation = automations.get(node.automation_id, {})
                action = actions.get(node.action_id, {})
                module = (modules.get(('base.automation', node.automation_id))
                          or modules.get(('ir.actions.server', node.action_id)))
                origin_type, origin_module = self._profiler_origin(module)
                kind = self._profiler_action_kind(
                    action.get('state'), action.get('evaluation_type'), bool(automation.get('ai_agent_id')),
                )
                duration_ms = node.duration * 1000
                children = node.children.values()
                status = node.status
                if rolled_back and status == 'done':
                    status = 'rolled_back'
                vals = {
                    'session_id': chain.session_id,
                    'trace_key': chain.trace_key,
                    'call_depth': depths[node],
                    'chain_depth': chain_depth,
                    'is_recursive': self._profiler_is_recursive(node),
                    'automation_id': node.automation_id if node.automation_id in automations else False,
                    'server_action_id': node.action_id if node.action_id in actions else False,
                    'automation_name': automation.get('name') or False,
                    'action_name': action.get('name') or self.env._('Deleted action %s', node.action_id),
                    'origin_type': origin_type,
                    'origin_module': origin_module,
                    'trigger': node.trigger or automation.get('trigger') or False,
                    'trigger_model': node.model,
                    'action_kind': kind,
                    'record_count': len(node.record_ids),
                    'call_count': max(node.call_count, 1),
                    'duration_ms': duration_ms,
                    'self_duration_ms': max(duration_ms - sum(child.duration for child in children) * 1000, 0.0),
                    'max_call_ms': node.max_call * 1000,
                    'sql_query_count': node.queries,
                    'self_sql_query_count': max(node.queries - sum(child.queries for child in children), 0),
                    'is_slow': duration_ms > threshold,
                    'status': status,
                    'user_id': chain.user_id if chain.user_id in user_ids else False,
                    'execution_datetime': datetime.fromtimestamp(
                        node.wall_start or chain.wall_start, UTC,
                    ).replace(tzinfo=None),
                    'start_offset_ms': ((node.first_start or chain.first_start) - chain.first_start) * 1000,
                    'note': agent_note if kind == 'ai_agent' else False,
                }
                if node.parent is None:
                    vals['entry_point'] = self._profiler_entry_point(chain, crons)
                vals_by_node[node] = (depths[node], vals)
        log_by_node = {}
        for depth in sorted({depth for depth, dummy in vals_by_node.values()}):
            level = [node for node, (node_depth, dummy) in vals_by_node.items() if node_depth == depth]
            vals_list = []
            for node in level:
                vals = vals_by_node[node][1]
                if node.parent is not None:
                    vals['parent_id'] = log_by_node[node.parent]
                vals_list.append(vals)
            for node, log in zip(level, self.create(vals_list)):
                log_by_node[node] = log.id
        self._profiler_count_rows(chains, log_by_node)

    @api.model
    def _profiler_is_recursive(self, node) -> bool:
        """Return whether the rule of ``node`` already runs higher in the same chain.
        A called action of a multi action carries the rule of its parent, so it is not a second run."""
        if not node.automation_id or node.trigger == 'child':
            return False
        parent = node.parent
        while parent is not None:
            if parent.automation_id == node.automation_id:
                return True
            parent = parent.parent
        return False

    @api.model
    def _profiler_entry_point(self, chain, crons) -> str:
        """Return the entry point text of a top row."""
        if chain.cron_id:
            name = crons.get(chain.cron_id, {}).get('cron_name') or chain.cron_id
            return f'cron: {name}'
        return chain.entry_point or 'other'

    @api.model
    def _profiler_count_rows(self, chains, log_by_node) -> None:
        """Add the new rows to their sessions and end a window that reached its row cap."""
        rows = {}
        for chain in chains:
            rows[chain.session_id] = rows.get(chain.session_id, 0) + sum(
                1 for node in chain.iter_tree() if node in log_by_node
            )
        sessions = self.env['automation.profiler.session']
        sessions.flush_model(['row_count'])
        capped = []
        for session_id, count in sorted(rows.items()):
            # a conflict with a parallel writer is tried again, so it is not logged as an error
            # noinspection PyTypeChecker
            self.env.cr.execute(SQL(
                'UPDATE automation_profiler_session SET row_count = row_count + %s WHERE id = %s '
                'RETURNING row_count, row_cap',
                count, session_id,
            ), log_exceptions=False)
            row = self.env.cr.fetchone()
            if row and row[0] >= row[1]:
                capped.append(session_id)
        sessions.invalidate_model(['row_count'])
        sessions.browse(capped)._end_window('row_cap')

    @api.autovacuum
    def _gc_profiler_logs(self) -> tuple:
        """Delete the log rows older than the retention period, one batch per call."""
        days = self.env['ir.config_parameter'].get_int('base_automation_profiler.retention_days', 7)
        limit_date = fields.Datetime.now() - timedelta(days=max(days, 1))
        logs = self.sudo().search(  # sudo: the daily clean-up runs for every database user
            [('execution_datetime', '<', limit_date), ('parent_id', '=', False)], limit=GC_UNLINK_LIMIT,
        )
        logs.unlink()
        return len(logs), len(logs) == GC_UNLINK_LIMIT

    def action_open_automation(self) -> dict:
        """Open the automation rule of this row."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'base.automation',
            'res_id': self.automation_id.id,
            'view_mode': 'form',
        }

    def action_deactivate_automation(self) -> bool:
        """Archive the rule of this recursive row and note who did it in the chatter of the rule."""
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(self.env._('Only users with Settings access can deactivate an automation rule.'))
        rule = self.automation_id
        if not rule.active:
            return True
        rule.active = False
        rule.message_post(body=self.env._(
            'Deactivated by %(user)s from the Automation Profiler: the rule called itself in session %(session)s.',
            user=self.env.user.name, session=self.session_id.display_name,
        ))
        return True

    def action_export_trace(self) -> dict:
        """Open the export dialog for a trace of the selected rows."""
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Export Trace'),
            'res_model': 'automation.profiler.export',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_export_type': 'trace',
                'default_session_id': self[:1].session_id.id,
                'default_log_ids': self.ids,
            },
        }
