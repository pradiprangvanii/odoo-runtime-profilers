# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo.tests import tagged

from .common import AutomationProfilerCommon


@tagged('post_install', '-at_install')
class TestProfilerChain(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.category = cls.env['res.partner.category'].create({'name': 'Chain category'})
        cls.first, cls.second = cls.env['res.partner'].create([{'name': 'Chain one'}, {'name': 'Chain two'}])
        cls.rule_a = cls._create_rule(
            'Rule A', cls.partner_model,
            f"env['res.partner.category'].browse({cls.category.id}).write({{'color': 2}})",
            filter_domain="[('function', '=', 'chain')]",
        )
        cls.rule_b = cls._create_rule(
            'Rule B', cls.category_model,
            f"env['res.partner'].browse({cls.second.id}).write({{'function': 'chain'}})",
        )

    def test_nested_rule_parent_and_recursion(self):
        session = self._start_window()
        self.first.write({'function': 'chain'})
        self._flush_profiler()
        logs = self._logs(session)
        top = logs.filtered(lambda log: log.call_depth == 1)
        self.assertEqual(top.automation_id, self.rule_a)
        nested_b = logs.filtered(lambda log: log.call_depth == 2)
        self.assertEqual(nested_b.automation_id, self.rule_b)
        self.assertEqual(nested_b.parent_id, top)
        self.assertEqual(nested_b.trigger, 'on_create_or_write')
        self.assertEqual(nested_b.trigger_model, 'res.partner.category')
        third = logs.filtered(lambda log: log.call_depth == 3)
        self.assertEqual(third.automation_id, self.rule_a)
        self.assertEqual(third.parent_id, nested_b)
        self.assertTrue(third.is_recursive)
        self.assertFalse((top | nested_b).filtered('is_recursive'))
        self.assertEqual(set(logs.mapped('chain_depth')), {3})
        self.assertLessEqual(nested_b.duration_ms, top.duration_ms)
        self.assertAlmostEqual(top.self_duration_ms, top.duration_ms - nested_b.duration_ms, delta=0.02)
        cascades = self.env['automation.profiler.log'].search([
            ('session_id', '=', session.id), ('call_depth', '=', 1), ('chain_depth', '>=', 2),
        ])
        self.assertEqual(cascades, top)
