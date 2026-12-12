# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import models

from odoo.addons.base_automation_profiler import profiler


class IrActionsServer(models.Model):
    _inherit = 'ir.actions.server'

    def run(self):
        """Measure each action while a profiling window is open; return what the core method returns."""
        if len(self) > 1 and profiler.capture_session(self.env) is not None:
            result = False
            for action in self:
                action_result = action.run()
                if action.sudo()._get_runner()[0]:  # sudo: match core ir.actions.server runner access
                    result = action_result
            return result
        token = profiler.enter_action(self.sudo()) if len(self) == 1 else None  # sudo: users cannot read action
        if token is None:
            return super().run()
        failed = True
        try:
            result = super().run()
            failed = False
            return result
        finally:
            profiler.exit_action(self.env, token, failed)
