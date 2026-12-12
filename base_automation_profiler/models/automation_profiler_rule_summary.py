# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import fields, models, tools
from odoo.tools import SQL


class AutomationProfilerRuleSummary(models.Model):
    _name = 'automation.profiler.rule.summary'
    _description = 'Automation Profiler Rule Summary'
    _explanation = (
        'One line per action of one profiling session, read from the log rows: runs, calls, records, average, p95, '
        'longest and total time. A database view, ranked by total time.'
    )
    _auto = False
    _order = 'total_ms desc'
    _rec_name = 'action_name'

    session_id = fields.Many2one('automation.profiler.session', string='Session', readonly=True)
    automation_id = fields.Many2one('base.automation', string='Automation Rule', readonly=True)
    server_action_id = fields.Many2one('ir.actions.server', string='Server Action', readonly=True)
    automation_name = fields.Char(string='Rule', readonly=True)
    action_name = fields.Char(string='Action', readonly=True)
    trigger_model = fields.Char(string='Model', readonly=True)
    runs = fields.Integer(readonly=True, aggregator='sum')
    calls = fields.Integer(readonly=True, aggregator='sum')
    records = fields.Integer(readonly=True, aggregator='sum')
    avg_ms = fields.Float(string='Average (ms)', readonly=True, digits=(16, 2), aggregator='avg')
    p95_ms = fields.Float(
        string='p95 (ms)', readonly=True, digits=(16, 2), aggregator='max',
        help='95 % of the runs of this action took this time or less.',
    )
    max_ms = fields.Float(string='Max (ms)', readonly=True, digits=(16, 2), aggregator='max')
    total_ms = fields.Float(string='Total Time (ms)', readonly=True, digits=(16, 1), aggregator='sum')
    queries = fields.Integer(readonly=True, aggregator='sum')
    slow_runs = fields.Integer(string='Slow Runs', readonly=True, aggregator='sum')

    def init(self) -> None:
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env['automation.profiler.log'].flush_model()
        self.env.cr.execute(SQL("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT ROW_NUMBER() OVER (ORDER BY log.session_id, log.automation_id, log.server_action_id,
                                                   log.action_name, log.trigger_model) AS id,
                       log.session_id,
                       log.automation_id,
                       log.server_action_id,
                       MAX(log.automation_name) AS automation_name,
                       log.action_name,
                       log.trigger_model,
                       COUNT(*) AS runs,
                       SUM(log.call_count) AS calls,
                       SUM(log.record_count) AS records,
                       AVG(log.duration_ms) AS avg_ms,
                       PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY log.duration_ms) AS p95_ms,
                       MAX(log.duration_ms) AS max_ms,
                       SUM(log.duration_ms) AS total_ms,
                       SUM(log.sql_query_count) AS queries,
                       COUNT(*) FILTER (WHERE log.is_slow) AS slow_runs
                  FROM automation_profiler_log log
                 GROUP BY log.session_id, log.automation_id, log.server_action_id, log.action_name, log.trigger_model
            )
        """, SQL.identifier(self._table)))
