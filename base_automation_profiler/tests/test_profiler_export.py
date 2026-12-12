# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import base64
import json

from odoo import Command, release
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import AutomationProfilerCommon


@tagged('post_install', '-at_install')
class TestProfilerExport(AutomationProfilerCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Export partner'})
        cls.multi = cls.env['ir.actions.server'].create({
            'name': 'Export multi action',
            'model_id': cls.partner_model.id,
            'state': 'multi',
            'child_ids': [
                Command.create({
                    'name': f'Export child {index}',
                    'model_id': cls.partner_model.id,
                    'state': 'code',
                    'code': f"record.write({{'ref': 'child {index}'}})",
                })
                for index in range(2)
            ],
        })

    def _run_multi(self):
        context = {'active_model': 'res.partner', 'active_ids': self.partner.ids, 'active_id': self.partner.id}
        self.multi.with_context(**context).run()

    def _export(self, session, export_type, logs=None) -> dict:
        wizard = self.env['automation.profiler.export'].create({
            'export_type': export_type,
            'session_id': session.id,
            'log_ids': [Command.set(logs.ids if logs else [])],
        })
        wizard.action_generate()
        self.assertTrue(wizard.filename.endswith('.json'))
        return json.loads(base64.b64decode(wizard.file))

    def test_trace_nests_calls_inside_their_parent(self):
        session = self._start_window()
        self._run_multi()
        self._run_multi()
        self._flush_profiler()
        trace = self._export(session, 'trace')
        self.assertEqual(trace['displayTimeUnit'], 'ms')
        spans = [event for event in trace['traceEvents'] if event['ph'] == 'X']
        tracks = [event for event in trace['traceEvents'] if event['ph'] == 'M']
        self.assertEqual(len(tracks), 2, 'one track per chain')
        self.assertEqual(len(spans), 6)
        for track in tracks:
            parent, *children = [event for event in spans if event['tid'] == track['tid']]
            self.assertEqual(parent['cat'], 'multi')
            self.assertEqual(len(children), 2)
            for child in children:
                self.assertGreaterEqual(child['ts'], parent['ts'])
                self.assertLessEqual(child['ts'] + child['dur'], parent['ts'] + parent['dur'] + 0.01)
            self.assertLessEqual(children[0]['ts'] + children[0]['dur'], children[1]['ts'] + 0.01)
            self.assertEqual(set(parent['args']), {
                'model', 'records', 'calls', 'queries', 'own_time_ms', 'slow', 'recursive', 'status',
            })

    def test_trace_of_selected_rows_only(self):
        session = self._start_window()
        self._run_multi()
        self._run_multi()
        self._flush_profiler()
        first_top = self._logs(session).filtered(lambda log: log.call_depth == 1)[:1]
        trace = self._export(session, 'trace', first_top.child_ids[:1])
        self.assertEqual(len([event for event in trace['traceEvents'] if event['ph'] == 'X']), 3)

    def test_trace_of_empty_session_refused(self):
        session = self._start_window()
        with self.assertRaises(UserError):
            self._export(session, 'trace')

    def test_baseline_entries(self):
        session = self._start_window()
        self._run_multi()
        self._flush_profiler()
        baseline = self._export(session, 'baseline')
        self.assertEqual(baseline['format'], 'automation_profiler_baseline')
        self.assertEqual(baseline['format_version'], 1)
        self.assertEqual(baseline['odoo_version'], release.series)
        self.assertEqual(len(baseline['entries']), 3)
        names = {entry['key']['action_name'] for entry in baseline['entries']}
        self.assertEqual(names, {'Export multi action', 'Export child 0', 'Export child 1'})
        for entry in baseline['entries']:
            self.assertEqual(entry['runs'], 1)
            self.assertEqual(entry['records'], 1)
            self.assertGreaterEqual(entry['duration_ms']['max'], entry['duration_ms']['avg'])
