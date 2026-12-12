# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import fields, models


class AutomationProfilerStart(models.TransientModel):
    _name = 'automation.profiler.start'
    _description = 'Start Automation Profiling'

    duration = fields.Selection(
        [('15', '15 minutes'), ('30', '30 minutes'), ('60', '60 minutes')],
        required=True,
        default='15',
    )

    def action_start(self) -> dict:
        """Open a profiling window for the chosen time and show its session."""
        self.ensure_one()
        session = self.env['automation.profiler.session']._start_window(int(self.duration))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'automation.profiler.session',
            'res_id': session.id,
            'view_mode': 'form',
        }
