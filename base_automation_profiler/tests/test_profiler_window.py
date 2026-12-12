# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import AutomationProfilerCommon
from odoo.addons.base_automation_profiler import profiler


@tagged('post_install', '-at_install')
class TestProfilerWindow(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rule = cls._create_rule('Window rule', cls.partner_model, "record.write({'ref': 'profiled'})")
        cls.target = cls.env['res.partner'].create({'name': 'Window target'})

    def test_start_sets_parameters(self):
        session = self._start_window(30)
        params = self.env['ir.config_parameter']
        self.assertEqual(params.get_param('base_automation_profiler.session_id'), str(session.id))
        self.assertEqual(
            params.get_param('base_automation_profiler.active_until'),
            fields.Datetime.to_string(session.date_planned_end),
        )
        self.assertEqual(session.state, 'active')
        self.assertEqual(session.row_cap, 200000)
        self.assertEqual(self.env['automation.profiler.session']._get_active_session(), session)
        self.assertEqual(profiler.capture_session(self.env), session.id)

    def test_only_fixed_durations(self):
        with self.assertRaises(UserError):
            self.env['automation.profiler.session']._start_window(45)

    def test_stop_and_replace_write_the_reason(self):
        first = self._start_window()
        second = self._start_window()
        self.assertEqual(first.stop_reason, 'replaced')
        self.assertTrue(first.date_end)
        self.assertEqual(first.state, 'ended')
        second.action_stop()
        self.assertEqual(second.stop_reason, 'stopped')
        self.assertFalse(self.env['ir.config_parameter'].get_param('base_automation_profiler.active_until'))
        self.assertIsNone(profiler.capture_session(self.env))

    def test_start_dialog_and_settings_stop(self):
        dialog = self.env['automation.profiler.start'].create({'duration': '60'})
        action = dialog.action_start()
        session = self.env['automation.profiler.session'].browse(action['res_id'])
        self.assertEqual(session.date_planned_end - session.date_start, timedelta(minutes=60))
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.profiler_session_id, session)
        settings.action_profiler_stop()
        self.assertEqual(session.stop_reason, 'stopped')

    def test_settings_page_shows_the_open_window(self):
        session = self._start_window()
        # the call the web client makes when the Settings page opens, with company_id from its view
        spec = {'company_id': {}, 'profiler_session_id': {}}
        result = self.env['res.config.settings'].onchange({}, [], spec)
        self.assertEqual(result['value']['profiler_session_id'], session.id)

    def test_past_end_means_off(self):
        session = self._start_window()
        past = fields.Datetime.now() - timedelta(minutes=1)
        params = self.env['ir.config_parameter']
        params.set_param('base_automation_profiler.active_until', fields.Datetime.to_string(past))
        self.assertIsNone(profiler.capture_session(self.env))
        self.target.write({'function': 'after the end'})
        self._flush_profiler()
        self.assertFalse(self._logs(session))

    def test_expired_session_closed_by_clean_up(self):
        session = self._start_window()
        session.sudo().write({
            'date_start': fields.Datetime.now() - timedelta(hours=2),
            'date_planned_end': fields.Datetime.now() - timedelta(hours=1),
        })
        self.env['automation.profiler.session']._gc_expired_sessions()
        self.assertEqual(session.stop_reason, 'expired')
        self.assertFalse(self.env['ir.config_parameter'].get_param('base_automation_profiler.active_until'))

    def test_state_search(self):
        session = self._start_window()
        Session = self.env['automation.profiler.session']
        self.assertIn(session, Session.search([('state', '=', 'active')]))
        session.action_stop()
        self.assertIn(session, Session.search([('state', '=', 'ended')]))
        self.assertNotIn(session, Session.search([('state', '=', 'active')]))

    def test_no_window_adds_no_query(self):
        self.target.write({'function': 'warm up'})
        self.env.flush_all()
        counts = []
        for gate in (profiler.capture_session, lambda env: None):
            with patch.object(profiler, 'capture_session', gate):
                self.env.invalidate_all()
                before = self.env.cr.sql_log_count
                self.target.write({'function': f'count {len(counts)}'})
                self.env.flush_all()
                counts.append(self.env.cr.sql_log_count - before)
        self.assertEqual(counts[0], counts[1])
        self._flush_profiler()
        self.assertFalse(self.env['automation.profiler.log'].search([]))
