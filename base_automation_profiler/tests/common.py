# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import contextlib
import os

from odoo import Command
from odoo.tests import new_test_user

from odoo.addons.base.tests.common import BaseCommon
from odoo.addons.base_automation_profiler import profiler


class AutomationBudgetMixin:
    """Test mixin: ``assertAutomationBudget`` fails a test when a rule run goes over its time or query budget.
    The time budget is multiplied by the environment variable ``AUTOMATION_BUDGET_MS_FACTOR`` (default 1)."""

    @contextlib.contextmanager
    def assertAutomationBudget(self, max_ms=250, max_queries=30, automations=None):
        """Check every rule and action run of the block, or only those of ``automations``."""
        profiler.start_budget(self.env)
        try:
            yield
        finally:
            chains = profiler.stop_budget(self.env)
        factor = float(os.environ.get('AUTOMATION_BUDGET_MS_FACTOR') or 1)
        limit_ms = max_ms * factor
        nodes = [node for chain in chains for node in chain.iter_tree()]
        if automations is not None:
            nodes = [node for node in nodes if node.automation_id in automations.ids]
        over = [
            node for node in nodes
            if node.duration * 1000 > limit_ms or (max_queries is not None and node.queries > max_queries)
        ]
        if not over:
            return
        names = self._automation_budget_names(over)
        lines = [
            f'{names[node.automation_id] or "-"} / {names["action", node.action_id]} on {node.model}: '
            f'{len(node.record_ids)} records, {node.duration * 1000:.1f} ms (budget {limit_ms:.1f}), '
            f'{node.queries} queries (budget {max_queries})'
            for node in over
        ]
        self.fail('Automation budget exceeded:\n' + '\n'.join(lines))

    def _automation_budget_names(self, nodes):
        """Return rule names by id and action names by ``('action', id)`` for the failure message."""
        env = self.env(su=True)
        rules = env['base.automation'].with_context(active_test=False).browse(
            {node.automation_id for node in nodes if node.automation_id},
        ).exists()
        actions = env['ir.actions.server'].browse({node.action_id for node in nodes}).exists()
        names = {False: ''}
        names.update({rule.id: rule.name for rule in rules})
        names.update({('action', action.id): action.name for action in actions})
        for node in nodes:
            names.setdefault(node.automation_id, f'#{node.automation_id}')
            names.setdefault(('action', node.action_id), f'#{node.action_id}')
        return names


class AutomationProfilerCommon(BaseCommon):

    @classmethod
    def setup_independent_user(cls):
        return new_test_user(
            cls.env, login='profiler_admin', groups='base.group_system,base.group_partner_manager',
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner_model = cls.env['ir.model']._get('res.partner')
        cls.category_model = cls.env['ir.model']._get('res.partner.category')

    def setUp(self):
        """Patch the models for the rules of the class, and remove the patches before the model attribute check."""
        super().setUp()
        automation = self.env['base.automation']
        automation._unregister_hook()
        automation._register_hook()
        self.addCleanup(automation._unregister_hook)

    @classmethod
    def _create_rule(cls, name, model, code, **values):
        """Create an automation rule on save with one Python code action."""
        return cls.env['base.automation'].create({
            'name': name,
            'model_id': model.id,
            'trigger': 'on_create_or_write',
            'action_server_ids': [Command.create({
                'name': f'{name} action',
                'model_id': model.id,
                'state': 'code',
                'code': code,
            })],
            **values,
        })

    def _start_window(self, minutes=15):
        return self.env['automation.profiler.session']._start_window(minutes)

    def _flush_profiler(self):
        """Run the writer the way a commit does."""
        self.env.flush_all()
        self.env.cr.postcommit.run()
        self.env.invalidate_all()

    def _logs(self, session):
        return self.env['automation.profiler.log'].search([('session_id', '=', session.id)], order='call_depth, id')
