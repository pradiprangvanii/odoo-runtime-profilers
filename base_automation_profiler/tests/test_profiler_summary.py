# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import base64
import json
import logging
import statistics
import time
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import AutomationProfilerCommon
from odoo.addons.base_automation_profiler import profiler

_logger = logging.getLogger(__name__)


@tagged('post_install', '-at_install')
class TestProfilerSummary(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rule = cls._create_rule('Summary rule', cls.partner_model, "record.write({'ref': 'profiled'})")
        cls.session = cls.env['automation.profiler.session'].create({
            'name': 'Summary session',
            'date_start': '2026-01-01 10:00:00',
            'date_planned_end': '2026-01-01 10:15:00',
            'date_end': '2026-01-01 10:15:00',
            'row_cap': 100,
        })
        cls.partners = cls.env['res.partner'].create([{'name': f'Batch {index}'} for index in range(100)])

    def _log(self, duration, **values):
        return self.env['automation.profiler.log'].sudo().create({
            'session_id': self.session.id,
            'trace_key': f'trace-{duration}',
            'automation_id': self.rule.id,
            'automation_name': self.rule.name,
            'action_name': 'Summary action',
            'trigger_model': 'res.partner',
            'duration_ms': duration,
            'sql_query_count': 2,
            'execution_datetime': '2026-01-01 10:01:00',
            **values,
        })

    def test_p95_per_rule(self):
        for duration in range(1, 21):
            self._log(float(duration))
        line = self.env['automation.profiler.rule.summary'].search([('session_id', '=', self.session.id)])
        self.assertEqual(len(line), 1)
        self.assertEqual(line.runs, 20)
        self.assertAlmostEqual(line.avg_ms, 10.5)
        self.assertAlmostEqual(line.p95_ms, 19.05)
        self.assertAlmostEqual(line.max_ms, 20.0)
        self.assertEqual(line.queries, 40)

    def test_report_prints_one_regression_line(self):
        baseline = {
            'format': 'automation_profiler_baseline',
            'format_version': 1,
            'entries': [],
        }
        compare = self.env['automation.profiler.compare'].create({
            'baseline_file': base64.b64encode(json.dumps(baseline).encode()).decode(),
            'baseline_filename': 'baseline.json',
            'session_id': self.session.id,
        })
        entry = {
            'key': {'xmlid': '', 'automation_id': 0, 'automation_name': 'Rule', 'action_id': 0,
                    'action_name': 'Slower', 'model': 'res.partner', 'trigger': ''},
            'runs': 1, 'calls': 1, 'records': 2,
            'duration_ms': {'avg': 10.0, 'max': 10.0}, 'queries': {'avg': 5.0, 'max': 5},
        }
        slower = dict(entry, duration_ms={'avg': 20.0, 'max': 20.0})
        same = dict(entry, key=dict(entry['key'], action_name='Same'))
        lines = compare._compare_entries([entry, same], [slower, same])
        compare.line_ids = [(0, 0, values) for values in lines]
        summary = compare._report_summary()
        self.assertEqual((summary['compared'], summary['regression'], summary['same']), (2, 1, 1))
        html = self.env['ir.actions.report']._render_qweb_html(
            'base_automation_profiler.action_report_automation_compare', compare.ids,
        )[0].decode()
        self.assertEqual(html.count('o_regression_line'), 1)
        self.assertIn('Slower', html)
        self.assertEqual(compare.action_print_report()['report_name'],
                         'base_automation_profiler.report_automation_compare')

    def test_deactivate_recursive_rule(self):
        log = self._log(5.0, is_recursive=True)
        admin = new_test_user(self.env, login='summary_admin', name='Summary Admin', groups='base.group_system')
        log.with_user(admin).action_deactivate_automation()
        self.assertFalse(self.rule.active)
        self.assertIn('Summary Admin', self._rule_note())
        user = new_test_user(self.env, login='summary_user', groups='base.group_user')
        with self.assertRaises(AccessError):
            log.with_user(user).action_deactivate_automation()

    def _rule_note(self) -> str:
        return str(self.rule.message_ids[:1].body)

    def test_batch_write_no_window_adds_no_query(self):
        self.partners.write({'function': 'warm up'})
        self.env.flush_all()
        counts = []
        for gate in (lambda env: None, profiler.capture_session, lambda env: None, profiler.capture_session):
            with patch.object(profiler, 'capture_session', gate):
                self.env.invalidate_all()
                before = self.env.cr.sql_log_count
                self.partners.write({'function': f'count {len(counts)}'})
                self.env.flush_all()
                counts.append(self.env.cr.sql_log_count - before)
        self.assertEqual(counts[2], counts[3], 'the first two writes fill the caches')

    def test_batch_write_timing(self):
        """Log the time of a 100 record write with the capture off, with no window and with a window open."""
        def measure(label):
            times = []
            for index in range(5):
                self.env.invalidate_all()
                start = time.perf_counter()
                self.partners.write({'function': f'{label} {index}'})
                self.env.flush_all()
                times.append((time.perf_counter() - start) * 1000)
            return statistics.median(times)

        with patch.object(profiler, 'capture_session', lambda env: None):
            off_ms = measure('off')
        idle_ms = measure('idle')
        self._start_window()
        on_ms = measure('on')
        _logger.info('Profiler overhead, 100 record write: off %.1f ms, no window %.1f ms, window open %.1f ms',
                     off_ms, idle_ms, on_ms)
        self.assertTrue(self.env['automation.profiler.session']._get_active_session())

    def test_export_has_format_version(self):
        self.assertEqual(self.session._profiler_baseline()['format_version'], 1)
