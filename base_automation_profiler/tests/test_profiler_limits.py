# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import tagged

from .common import AutomationProfilerCommon
from odoo.addons.base_automation_profiler.hooks import uninstall_hook


@tagged('post_install', '-at_install')
class TestProfilerLimits(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Limits partner'})
        cls.multi = cls.env['ir.actions.server'].create({
            'name': 'Limits multi action',
            'model_id': cls.partner_model.id,
            'state': 'multi',
            'child_ids': [Command.create({
                'name': 'Limits child',
                'model_id': cls.partner_model.id,
                'state': 'code',
                'code': "record.write({'ref': 'limits'})",
            })],
        })

    def _run_multi(self):
        context = {'active_model': 'res.partner', 'active_ids': self.partner.ids, 'active_id': self.partner.id}
        self.multi.with_context(**context).run()

    def test_row_cap_ends_the_window(self):
        self.env['ir.config_parameter'].set_param('base_automation_profiler.row_cap', 2)
        session = self._start_window()
        self._run_multi()
        self._flush_profiler()
        self.assertEqual(session.row_count, 2)
        self.assertEqual(session.stop_reason, 'row_cap')
        self.assertFalse(self.env['ir.config_parameter'].get_param('base_automation_profiler.active_until'))
        self._run_multi()
        self._flush_profiler()
        self.assertEqual(len(self._logs(session)), 2, 'no row after the cap')

    def test_retention_removes_old_chains(self):
        self.env['ir.config_parameter'].set_param('base_automation_profiler.retention_days', 3)
        session = self._start_window()
        self._run_multi()
        self._run_multi()
        self._flush_profiler()
        old_top, new_top = self._logs(session).filtered(lambda log: log.call_depth == 1).sorted('id')
        old_date = fields.Datetime.now() - timedelta(days=4)
        old_top.sudo().write({'execution_datetime': old_date})  # sudo: log rows are read-only
        removed, more = self.env['automation.profiler.log']._gc_profiler_logs()
        self.assertEqual((removed, more), (1, False))
        logs = self._logs(session)
        self.assertEqual(len(logs), 2)
        self.assertIn(new_top, logs)
        self.assertNotIn(old_top.id, logs.ids)

    def test_rolled_back_chains_are_marked(self):
        session = self._start_window()
        self._run_multi()
        self.env.flush_all()
        self.env.cr.postrollback.run()
        self.env.invalidate_all()
        self.assertEqual(set(self._logs(session).mapped('status')), {'rolled_back'})

    def test_uninstall_hook_clears_the_window(self):
        self._start_window()
        uninstall_hook(self.env)
        params = self.env['ir.config_parameter']
        self.assertFalse(params.get_param('base_automation_profiler.active_until'))
        self.assertFalse(params.get_param('base_automation_profiler.session_id'))
