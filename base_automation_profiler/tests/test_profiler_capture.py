# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import contextlib
import threading
from unittest.mock import patch

import psycopg2.errors

from odoo import Command
from odoo.exceptions import UserError
from odoo.modules import module as odoo_module
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import AutomationProfilerCommon


@tagged('post_install', '-at_install')
class TestProfilerCapture(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partners = cls.env['res.partner'].create([{'name': f'Batch partner {index}'} for index in range(150)])
        cls.rule = cls._create_rule(
            'Batch rule', cls.partner_model, "record.write({'ref': 'profiled'})",
            filter_domain="[('function', '=', 'batch')]",
        )
        cls.failing_rule = cls._create_rule(
            'Failing rule', cls.partner_model, "raise UserError('Refused by the rule')",
            filter_domain="[('function', '=', 'refuse')]",
        )
        Action = cls.env['ir.actions.server']
        cls.multi = Action.create({
            'name': 'Profiled multi action',
            'model_id': cls.partner_model.id,
            'state': 'multi',
            'child_ids': [
                Command.create({
                    'name': 'First child',
                    'model_id': cls.partner_model.id,
                    'state': 'code',
                    'code': "record.write({'ref': 'first'})",
                }),
                Command.create({
                    'name': 'Second child',
                    'model_id': cls.partner_model.id,
                    'state': 'code',
                    'code': "record.write({'ref': 'second'})",
                }),
            ],
        })

    def test_batch_write_gives_one_row(self):
        session = self._start_window()
        self.partners.write({'function': 'batch'})
        self._flush_profiler()
        log = self._logs(session)
        self.assertEqual(len(log), 1)
        self.assertEqual(log.automation_id, self.rule)
        self.assertEqual(log.server_action_id, self.rule.action_server_ids)
        self.assertEqual(log.record_count, 150)
        self.assertEqual(log.call_count, 150)
        self.assertGreater(log.sql_query_count, 0)
        self.assertEqual(log.trigger, 'on_create_or_write')
        self.assertEqual(log.trigger_model, 'res.partner')
        self.assertEqual(log.action_kind, 'python')
        self.assertEqual(log.status, 'done')
        self.assertEqual(log.user_id, self.env.user)
        self.assertEqual((log.call_depth, log.chain_depth), (1, 1))
        self.assertEqual(log.origin_type, 'manual')
        self.assertGreaterEqual(log.duration_ms, log.max_call_ms)
        self.assertEqual(session.row_count, 1)

    def test_multi_action_parent_and_children(self):
        session = self._start_window()
        partner = self.partners[0]
        self.multi.with_context(active_model='res.partner', active_ids=partner.ids, active_id=partner.id).run()
        self._flush_profiler()
        logs = self._logs(session)
        parent = logs.filtered(lambda log: log.call_depth == 1)
        children = logs - parent
        self.assertEqual(parent.server_action_id, self.multi)
        self.assertEqual(parent.action_kind, 'multi')
        self.assertEqual(parent.trigger, 'action')
        self.assertEqual(children.server_action_id, self.multi.child_ids)
        self.assertEqual(children.parent_id, parent)
        self.assertEqual(set(children.mapped('trigger')), {'child'})
        self.assertEqual(set(logs.mapped('chain_depth')), {2})
        self.assertEqual(len(set(logs.mapped('trace_key'))), 1)
        self.assertEqual(parent.sql_query_count, parent.self_sql_query_count + sum(children.mapped('sql_query_count')))

    def test_called_actions_of_a_rule_are_not_recursive(self):
        rule = self.env['base.automation'].create({
            'name': 'Review rule',
            'model_id': self.partner_model.id,
            'trigger': 'on_create_or_write',
            'filter_domain': "[('function', '=', 'review')]",
            'action_server_ids': [Command.create({
                'name': 'Review steps',
                'model_id': self.partner_model.id,
                'state': 'multi',
                'child_ids': [
                    Command.create({
                        'name': name, 'model_id': self.partner_model.id, 'state': 'code', 'code': 'record.name',
                    })
                    for name in ('First review step', 'Second review step')
                ],
            })],
        })
        session = self._start_window()
        self.partners[2].write({'function': 'review'})
        self._flush_profiler()
        logs = self._logs(session)
        parent = logs.filtered(lambda log: log.call_depth == 1)
        children = logs - parent
        self.assertEqual(parent.automation_id, rule)
        self.assertEqual(len(children), 2)
        self.assertEqual(children.automation_id, rule)
        self.assertFalse(logs.filtered('is_recursive'))

    def test_cron_and_url_entry_points(self):
        session = self._start_window()
        cron = self.env.ref('base.autovacuum_job')
        partner = self.partners[1]
        context = {'active_model': 'res.partner', 'active_ids': partner.ids, 'active_id': partner.id}
        self.multi.child_ids[0].with_context(cron_id=cron.id, **context).run()
        with patch.object(threading.current_thread(), 'url', 'http://example.test/odoo/contacts?token=secret',
                          create=True):
            self.multi.child_ids[1].with_context(**context).run()
        self._flush_profiler()
        logs = self._logs(session)
        by_action = {log.server_action_id: log for log in logs}
        self.assertEqual(by_action[self.multi.child_ids[0]].entry_point, f'cron: {cron.cron_name}')
        self.assertEqual(by_action[self.multi.child_ids[0]].trigger, 'cron')
        self.assertEqual(by_action[self.multi.child_ids[1]].entry_point, '/odoo/contacts')
        self.assertFalse(any('secret' in (log.entry_point or '') for log in logs))

    def test_entry_point_hides_path_tokens(self):
        session = self._start_window()
        partner = self.partners[9]
        context = {'active_model': 'res.partner', 'active_ids': partner.ids, 'active_id': partner.id}
        token = '1f0e2d3c-4b5a-4978-8a9b-0c1d2e3f4a5b'
        url = f'http://example.test/survey/submit/{token}/{token}'
        with patch.object(threading.current_thread(), 'url', url, create=True):
            self.multi.child_ids[0].with_context(**context).run()
        self._flush_profiler()
        self.assertEqual(self._logs(session).entry_point, '/survey/submit/<token>/<token>')

    def test_caller_cron_id_does_not_drop_the_batch(self):
        session = self._start_window()
        partner = self.partners[10]
        context = {'active_model': 'res.partner', 'active_ids': partner.ids, 'active_id': partner.id}
        self.multi.child_ids[0].with_context(cron_id='not a cron', **context).run()
        self.multi.child_ids[1].with_context(**context).run()
        self._flush_profiler()
        logs = self._logs(session)
        self.assertEqual(len(logs), 2)
        self.assertEqual(set(logs.mapped('trigger')), {'action'})

    def test_user_runs_actions_in_a_window(self):
        user = new_test_user(self.env, login='profiler_runner', groups='base.group_user,base.group_partner_manager')
        session = self._start_window()
        partner = self.partners[11]
        context = {'active_model': 'res.partner', 'active_ids': partner.ids, 'active_id': partner.id}
        self.multi.child_ids.with_user(user).with_context(**context).run()
        self.assertEqual(partner.ref, 'second')
        self._flush_profiler()
        logs = self._logs(session)
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs.user_id, user)

    @mute_logger('odoo.addons.base_automation.models.base_automation')
    def test_failing_rule_keeps_its_error(self):
        session = self._start_window()
        with self.assertRaisesRegex(UserError, 'Refused by the rule'):
            self.partners[2].write({'function': 'refuse'})
        self._flush_profiler()
        log = self._logs(session)
        self.assertEqual(log.automation_id, self.failing_rule)
        self.assertEqual(log.status, 'failed')

    @mute_logger('odoo.addons.base_automation_profiler.profiler')
    def test_writer_error_keeps_the_save(self):
        session = self._start_window()
        Log = type(self.env['automation.profiler.log'])
        with patch.object(Log, '_profiler_write_chains', side_effect=ValueError('writer down')):
            self.partners[3].write({'function': 'batch'})
            self._flush_profiler()
        self.assertEqual(self.partners[3].ref, 'profiled')
        self.assertFalse(self._logs(session))

    def test_writer_tries_again_after_a_conflict(self):
        session = self._start_window()
        Log = type(self.env['automation.profiler.log'])
        write = Log._profiler_write_chains
        calls = []

        def conflict_once(log, chains, rolled_back):
            calls.append(rolled_back)
            if len(calls) == 1:
                msg = 'a parallel writer changed the session row'
                raise psycopg2.errors.SerializationFailure(msg)
            return write(log, chains, rolled_back)

        # the writer of a running server, with its own cursor replaced by the test cursor
        with patch.object(odoo_module, 'current_test', None):
            self.partners[5].write({'function': 'batch'})
        test_cursor = contextlib.nullcontext(self.env.cr)
        with (
            patch.object(Log, '_profiler_write_chains', conflict_once),
            patch.object(type(self.env.registry), 'cursor', lambda registry, readonly=False: test_cursor),
        ):
            self._flush_profiler()
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(self._logs(session)), 1)
        self.assertEqual(session.row_count, 1)

    @mute_logger('odoo.addons.base_automation_profiler.profiler')
    def test_capture_error_keeps_the_save(self):
        session = self._start_window()
        with patch('odoo.addons.base_automation_profiler.profiler.ProfilerNode', side_effect=RuntimeError('boom')):
            self.partners[4].write({'function': 'batch'})
        self.assertEqual(self.partners[4].ref, 'profiled')
        self._flush_profiler()
        self.assertFalse(self._logs(session))
        self.partners[4].write({'function': False})
        self.partners[4].write({'function': 'batch'})
        self._flush_profiler()
        self.assertEqual(len(self._logs(session)), 1, 'capture works again in the next transaction')

    def test_slow_threshold(self):
        params = self.env['ir.config_parameter']
        for threshold, expected in ((0, True), (10000, False)):
            params.set_param('base_automation_profiler.slow_threshold_ms', threshold)
            session = self._start_window()
            self.partners[5:7].write({'function': 'batch'})
            self._flush_profiler()
            self.assertEqual(self._logs(session).mapped('is_slow'), [expected])
            self.partners[5:7].write({'function': False})

    def test_rows_hold_no_record_value(self):
        session = self._start_window()
        partner = self.partners[8]
        partner.write({'name': 'Confidential Name 4711', 'function': 'batch'})
        self._flush_profiler()
        logs = self._logs(session)
        self.assertTrue(logs)
        char_fields = [name for name, field in logs._fields.items() if field.type in ('char', 'text')]
        for log in logs:
            for name in char_fields:
                self.assertNotIn('4711', str(log[name] or ''), name)
