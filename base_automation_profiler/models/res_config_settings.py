# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    profiler_slow_threshold_ms = fields.Integer(
        string='Slow Threshold (ms)',
        config_parameter='base_automation_profiler.slow_threshold_ms',
        default=250,
    )
    profiler_retention_days = fields.Integer(
        string='Keep Log Rows (days)',
        config_parameter='base_automation_profiler.retention_days',
        default=7,
    )
    profiler_row_cap = fields.Integer(
        string='Row Cap per Window',
        config_parameter='base_automation_profiler.row_cap',
        default=200000,
    )
    profiler_session_id = fields.Many2one(
        'automation.profiler.session',
        string='Open Profiling Window',
        compute='_compute_profiler_session_id',
    )
    profiler_active_until = fields.Datetime(string='Profiling Until', related='profiler_session_id.date_planned_end')

    # a Settings field is computed when the page opens only if it depends on a field
    @api.depends('company_id')
    def _compute_profiler_session_id(self) -> None:
        session = self.env['automation.profiler.session']._get_active_session()
        for settings in self:
            settings.profiler_session_id = session

    @api.constrains('profiler_slow_threshold_ms', 'profiler_retention_days', 'profiler_row_cap')
    def _check_profiler_values(self) -> None:
        for settings in self:
            if settings.profiler_slow_threshold_ms < 0:
                raise ValidationError(self.env._('The slow threshold cannot be negative.'))
            if settings.profiler_retention_days < 1 or settings.profiler_row_cap < 1:
                raise ValidationError(self.env._('The retention and the row cap must be at least 1.'))

    def action_profiler_stop(self) -> dict:
        """End the open profiling window and reload the settings page."""
        self.env['automation.profiler.session']._get_active_session().action_stop()
        return {'type': 'ir.actions.client', 'tag': 'reload'}
