# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import AutomationProfilerCommon


@tagged('post_install', '-at_install')
class TestProfilerSecurity(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rule = cls._create_rule(
            'Security rule', cls.partner_model, "record.write({'ref': 'secured'})",
            filter_domain="[('function', '=', 'secured')]",
        )
        cls.internal_user = new_test_user(
            cls.env, login='profiler_internal', groups='base.group_user,base.group_partner_manager',
        )
        cls.other_admin = new_test_user(cls.env, login='profiler_admin_two', groups='base.group_system')
        cls.partner = cls.env['res.partner'].create({'name': 'Security partner'})

    def test_internal_user_is_profiled_but_reads_nothing(self):
        session = self._start_window()
        self.partner.with_user(self.internal_user).write({'function': 'secured'})
        self._flush_profiler()
        log = self._logs(session)
        self.assertEqual(log.user_id, self.internal_user)
        for model in ('automation.profiler.log', 'automation.profiler.session'):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.internal_user).search([])
        with self.assertRaises(AccessError):
            self.env['automation.profiler.start'].with_user(self.internal_user).create({'duration': '15'})

    def test_admin_reads_and_deletes_but_cannot_change_rows(self):
        session = self._start_window()
        self.partner.write({'function': 'secured'})
        self._flush_profiler()
        log = self._logs(session)
        with self.assertRaises(AccessError):
            log.write({'duration_ms': 0.0})
        with self.assertRaises(AccessError):
            log.copy()
        log.unlink()
        self.assertFalse(log.exists())

    def test_dialogs_are_private_to_their_creator(self):
        session = self._start_window()
        wizard = self.env['automation.profiler.export'].create({'export_type': 'baseline', 'session_id': session.id})
        self.assertFalse(self.env['automation.profiler.export'].with_user(self.other_admin).search(
            [('id', '=', wizard.id)],
        ))
