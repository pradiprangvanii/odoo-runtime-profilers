# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import api, fields, models
from odoo.exceptions import UserError


class AutomationProfilerCompareLine(models.TransientModel):
    _name = 'automation.profiler.compare.line'
    _description = 'Automation Profiler Comparison Line'
    _order = 'priority, duration_change_pct desc, id'

    compare_id = fields.Many2one('automation.profiler.compare', required=True, ondelete='cascade')
    match_key = fields.Char(string='Matched On')
    automation_name = fields.Char(string='Rule')
    action_name = fields.Char(string='Action')
    model = fields.Char()
    baseline_avg_ms = fields.Float(string='Baseline Time (ms)', digits=(16, 2), aggregator=None)
    current_avg_ms = fields.Float(string='Current Time (ms)', digits=(16, 2), aggregator=None)
    duration_change_pct = fields.Float(string='Time Change (%)', digits=(16, 1), aggregator=None)
    baseline_avg_queries = fields.Float(string='Baseline Queries', digits=(16, 1), aggregator=None)
    current_avg_queries = fields.Float(string='Current Queries', digits=(16, 1), aggregator=None)
    query_change_pct = fields.Float(string='Query Change (%)', digits=(16, 1), aggregator=None)
    baseline_avg_records = fields.Float(string='Baseline Records', digits=(16, 1), aggregator=None)
    current_avg_records = fields.Float(string='Current Records', digits=(16, 1), aggregator=None)
    status = fields.Selection(
        [
            ('regression', 'Regression'),
            ('improvement', 'Improvement'),
            ('same', 'Same'),
            ('new', 'New'),
            ('missing', 'Missing'),
        ],
        required=True,
    )
    priority = fields.Integer(compute='_compute_priority', store=True)

    @api.depends('status')
    def _compute_priority(self) -> None:
        order = {'regression': 1, 'new': 2, 'missing': 3, 'improvement': 4, 'same': 5}
        for line in self:
            line.priority = order.get(line.status, 9)

    def action_print_report(self) -> dict:
        """Print the upgrade report of the comparison these lines belong to."""
        compare = self.compare_id[:1] or self.env['automation.profiler.compare'].browse(
            self.env.context.get('profiler_compare_id'),
        ).exists()
        if not compare:
            raise UserError(self.env._('Run the comparison again to print its report.'))
        return compare.action_print_report()
