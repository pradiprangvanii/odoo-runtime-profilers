# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from odoo import models

from odoo.addons.base_automation_profiler import profiler


class BaseAutomation(models.Model):
    _inherit = 'base.automation'

    def _process(self, records, domain_post=None):
        """Open a profiler rule scope around the run when a profiling window is open."""
        scope = profiler.open_scope(self)
        if scope is None:
            return super()._process(records, domain_post=domain_post)
        try:
            return super()._process(records, domain_post=domain_post)
        finally:
            profiler.close_scope(self.env, scope)
