# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import base64
import json

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import AutomationProfilerCommon


@tagged('post_install', '-at_install')
class TestProfilerCompare(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.session = cls.env['automation.profiler.session'].create({
            'name': 'Compare session',
            'date_start': '2026-01-01 10:00:00',
            'date_planned_end': '2026-01-01 10:15:00',
            'date_end': '2026-01-01 10:15:00',
            'row_cap': 100,
        })

    @staticmethod
    def _entry(action_name, avg_ms, avg_queries, runs=1, xmlid='', automation_id=0, model='res.partner'):
        return {
            'key': {
                'xmlid': xmlid,
                'automation_id': automation_id,
                'automation_name': 'Rule',
                'action_id': 0,
                'action_name': action_name,
                'model': model,
                'trigger': '',
            },
            'runs': runs,
            'calls': runs,
            'records': runs * 2,
            'duration_ms': {'avg': avg_ms, 'max': avg_ms},
            'queries': {'avg': avg_queries, 'max': avg_queries},
        }

    def _wizard(self, content=None, **values):
        data = content if isinstance(content, bytes) else json.dumps(content or {}).encode()
        return self.env['automation.profiler.compare'].create({
            'baseline_file': base64.b64encode(data).decode(),
            'baseline_filename': 'baseline.json',
            'session_id': self.session.id,
            **values,
        })

    def test_status_per_line(self):
        wizard = self._wizard()
        lines = {line['action_name']: line for line in wizard._compare_entries(
            [
                self._entry('Slower', 10.0, 5),
                self._entry('Faster', 100.0, 20),
                self._entry('Same', 10.0, 5),
                self._entry('Gone', 10.0, 5),
            ],
            [
                self._entry('Slower', 13.0, 5),
                self._entry('Faster', 50.0, 10),
                self._entry('Same', 12.0, 6),
                self._entry('Added', 10.0, 5),
            ],
        )}
        self.assertEqual(lines['Slower']['status'], 'regression')
        self.assertAlmostEqual(lines['Slower']['duration_change_pct'], 30.0)
        self.assertEqual(lines['Faster']['status'], 'improvement')
        self.assertEqual(lines['Same']['status'], 'same')
        self.assertEqual(lines['Gone']['status'], 'missing')
        self.assertEqual(lines['Added']['status'], 'new')

    def test_query_growth_alone_is_a_regression(self):
        line, = self._wizard()._compare_entries([self._entry('Action', 10.0, 4)], [self._entry('Action', 10.0, 6)])
        self.assertEqual(line['status'], 'regression')
        self.assertAlmostEqual(line['query_change_pct'], 50.0)

    def test_match_tiers_and_combined_entries(self):
        wizard = self._wizard()
        line, = wizard._compare_entries(
            [self._entry('Action', 10.0, 4, xmlid='module.rule', automation_id=7)],
            [self._entry('Action', 10.0, 4, xmlid='module.rule', automation_id=99)],
        )
        self.assertEqual(line['status'], 'same', 'an external ID matches across databases')
        line, = wizard._compare_entries(
            [self._entry('Action', 10.0, 4, runs=1), self._entry('Action', 40.0, 4, runs=3)],
            [self._entry('Action', 32.5, 4, runs=2)],
        )
        self.assertAlmostEqual(line['baseline_avg_ms'], 32.5)
        self.assertEqual(line['status'], 'same')

    def test_compare_action_opens_regressions_first(self):
        baseline = {
            'format': 'automation_profiler_baseline',
            'format_version': 1,
            'entries': [self._entry('Gone', 10.0, 5)],
        }
        wizard = self._wizard(baseline)
        action = wizard.action_compare()
        self.assertEqual(action['res_model'], 'automation.profiler.compare.line')
        lines = self.env['automation.profiler.compare.line'].search(action['domain'])
        self.assertEqual(lines.mapped('status'), ['missing'])

    def test_malformed_entries_refused(self):
        entries = (
            {'key': 'rule'},
            {'key': {'xmlid': ['a']}},
            {'key': {}, 'runs': 'two'},
            {'key': {}, 'runs': 1, 'duration_ms': 5},
        )
        for entry in entries:
            baseline = {'format': 'automation_profiler_baseline', 'format_version': 1, 'entries': [entry]}
            with self.subTest(entry=entry), self.assertRaises(UserError):
                self._wizard(baseline).action_compare()

    def test_bad_files_refused(self):
        bad_files = (
            b'not json',
            {'format': 'other', 'format_version': 1, 'entries': []},
            {'format': 'automation_profiler_baseline', 'format_version': 2, 'entries': []},
            {'format': 'automation_profiler_baseline', 'format_version': 1, 'entries': 'none'},
        )
        for content in bad_files:
            with self.subTest(content=content), self.assertRaises(UserError):
                self._wizard(content).action_compare()
        with self.assertRaises(UserError):
            self._wizard({'format': 'automation_profiler_baseline', 'format_version': 1, 'entries': []},
                         threshold_pct=0).action_compare()
