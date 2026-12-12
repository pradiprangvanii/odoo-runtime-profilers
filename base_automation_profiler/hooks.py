# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).


def uninstall_hook(env) -> None:
    """Delete the window parameters that code sets; the ones with an external ID go with the module."""
    keys = ['base_automation_profiler.active_until', 'base_automation_profiler.session_id']
    env['ir.config_parameter'].sudo().search([('key', 'in', keys)]).unlink()  # sudo: parameters are system data
