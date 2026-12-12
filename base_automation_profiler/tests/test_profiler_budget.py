# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo.tests import tagged

from .common import AutomationBudgetMixin, AutomationProfilerCommon


@tagged('post_install', '-at_install')
class TestProfilerBudget(AutomationBudgetMixin, AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rule = cls._create_rule(
            'Budget rule', cls.partner_model, "record.write({'ref': 'budget'})",
            filter_domain="[('function', '=', 'budget')]",
        )
        cls.partner = cls.env['res.partner'].create({'name': 'Budget partner'})

    def test_within_budget_without_window(self):
        with self.assertAutomationBudget(max_ms=60000, max_queries=100):
            self.partner.write({'function': 'budget'})
        self.assertEqual(self.partner.ref, 'budget')
        self._flush_profiler()
        self.assertFalse(self.env['automation.profiler.log'].search([]), 'a budget block writes no row')

    def test_over_query_budget_fails_with_names(self):
        with self.assertRaises(self.failureException) as caught:
            with self.assertAutomationBudget(max_ms=60000, max_queries=0):
                self.partner.write({'function': 'budget'})
        self.assertIn('Budget rule', str(caught.exception))
        self.assertIn('1 records', str(caught.exception))

    def test_budget_limited_to_given_rules(self):
        other = self.env['base.automation'].browse()
        with self.assertAutomationBudget(max_ms=0, max_queries=0, automations=other):
            self.partner.write({'function': 'budget'})

    def test_nested_block_refused(self):
        with self.assertAutomationBudget():
            with self.assertRaises(ValueError):
                with self.assertAutomationBudget():
                    pass
