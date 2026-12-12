# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import models

from odoo.addons.base_automation_profiler import profiler


class IrActionsServer(models.Model):
    _inherit = 'ir.actions.server'

    def _run(self, records, eval_context):
        """Measure the run as one call of a profiler node when a profiling window is open."""
        token = profiler.enter_action(self, records)
        if token is None:
            return super()._run(records, eval_context)
        failed = True
        try:
            result = super()._run(records, eval_context)
            failed = False
            return result
        finally:
            profiler.exit_action(self.env, token, failed)
