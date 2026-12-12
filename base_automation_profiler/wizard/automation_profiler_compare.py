# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import base64
import binascii
import json

from odoo import Command, fields, models
from odoo.exceptions import UserError


class AutomationProfilerCompare(models.TransientModel):
    _name = 'automation.profiler.compare'
    _description = 'Compare Automation Profiler Baseline'

    baseline_file = fields.Binary(string='Baseline File', required=True, attachment=False)
    baseline_filename = fields.Char()
    session_id = fields.Many2one(
        'automation.profiler.session',
        string='Session',
        required=True,
        ondelete='cascade',
        help='The session recorded on this database after the upgrade.',
    )
    threshold_pct = fields.Float(string='Threshold (%)', default=25.0)
    line_ids = fields.One2many('automation.profiler.compare.line', 'compare_id', string='Lines')

    def action_compare(self) -> dict:
        """Compare the uploaded baseline with the session and open the result, regressions first."""
        self.ensure_one()
        if self.threshold_pct <= 0:
            raise UserError(self.env._('The threshold must be above zero.'))
        baseline = self._read_baseline()
        lines = self._compare_entries(baseline['entries'], self.session_id._profiler_baseline_entries())
        self.line_ids = [Command.clear()] + [Command.create(vals) for vals in lines]
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Comparison with %s', self.baseline_filename or self.env._('baseline')),
            'res_model': 'automation.profiler.compare.line',
            'view_mode': 'list',
            'domain': [('compare_id', '=', self.id)],
            'context': {'create': False, 'profiler_compare_id': self.id},
        }

    def action_print_report(self) -> dict:
        """Print the upgrade report of this comparison as one PDF."""
        self.ensure_one()
        return self.env.ref('base_automation_profiler.action_report_automation_compare').report_action(self, config=False)

    def _report_summary(self) -> dict:
        """Return the counts per status and the regression lines for the upgrade report."""
        self.ensure_one()
        statuses = self.line_ids.mapped('status')
        counts = {status: statuses.count(status) for status in ('regression', 'improvement', 'same', 'new', 'missing')}
        counts['compared'] = counts['regression'] + counts['improvement'] + counts['same']
        counts['regressions'] = self.line_ids.filtered(lambda line: line.status == 'regression')
        return counts

    def _read_baseline(self) -> dict:
        """Return the decoded baseline file, or raise a ``UserError`` for a file this version cannot read."""
        if self.baseline_file and len(self.baseline_file) > 28 * 1024 * 1024:
            raise UserError(self.env._('The baseline file is larger than 20 MB.'))
        try:
            content = base64.b64decode(self.baseline_file or b'')
        except binascii.Error:
            raise UserError(self.env._('The file is not a JSON file.')) from None
        try:
            baseline = json.loads(content)
        except (ValueError, RecursionError):
            raise UserError(self.env._('The file is not a JSON file.')) from None
        if not isinstance(baseline, dict) or baseline.get('format') != 'automation_profiler_baseline':
            raise UserError(self.env._('The file is not an automation profiler baseline.'))
        version = baseline.get('format_version')
        if not isinstance(version, int) or version != 1:
            raise UserError(self.env._('Baseline format version %s is not supported.', version))
        entries = baseline.get('entries')
        if not isinstance(entries, list) or not all(
            isinstance(entry, dict) and self._valid_entry(entry) for entry in entries
        ):
            raise UserError(self.env._('The baseline file has no valid entry list.'))
        return baseline

    @staticmethod
    def _valid_entry(entry) -> bool:
        """Return whether ``entry`` has the shape of an entry of a baseline file of this module."""
        key = entry.get('key')
        numbers = (int, float)
        measures = [entry.get(name) or {} for name in ('duration_ms', 'queries')]
        return (
            isinstance(key, dict)
            and all(value is None or isinstance(value, (str, int)) for value in key.values())
            and isinstance(entry.get('runs') or 0, int)
            and isinstance(entry.get('records') or 0, numbers)
            and all(isinstance(measure, dict) and isinstance(measure.get('avg', 0.0), numbers) for measure in measures)
        )

    def _compare_entries(self, baseline_entries, current_entries) -> list:
        """Match the entries tier by tier and return the values of the comparison lines."""
        tiers = (
            (self.env._('External ID'),
             lambda key: (key.get('xmlid'), key.get('action_name')) if key.get('xmlid') else None),
            (self.env._('Rule ID and name'),
             lambda key: ((key.get('automation_id'), key.get('automation_name'), key.get('action_name'))
                          if key.get('automation_id') else None)),
            (self.env._('Model and names'),
             lambda key: (key.get('model'), key.get('automation_name'), key.get('action_name'))),
        )
        old_left = list(baseline_entries)
        new_left = list(current_entries)
        lines = []
        for label, tier in tiers:
            old_groups = self._group_entries(old_left, tier)
            new_groups = self._group_entries(new_left, tier)
            matches = sorted(old_groups.keys() & new_groups.keys(), key=str)
            for match in matches:
                lines.append(self._line_values(old_groups[match], new_groups[match], label))
            used_old = {id(entry) for match in matches for entry in old_groups[match]}
            used_new = {id(entry) for match in matches for entry in new_groups[match]}
            old_left = [entry for entry in old_left if id(entry) not in used_old]
            new_left = [entry for entry in new_left if id(entry) not in used_new]
        lines += [self._line_values([entry], [], '') for entry in old_left]
        lines += [self._line_values([], [entry], '') for entry in new_left]
        return lines

    @staticmethod
    def _group_entries(entries, tier) -> dict:
        groups = {}
        for entry in entries:
            match = tier(entry.get('key') or {})
            if match is not None:
                groups.setdefault(match, []).append(entry)
        return groups

    @staticmethod
    def _combine(entries) -> dict:
        """Return run-weighted averages of time, queries and records over ``entries``."""
        runs = sum(entry.get('runs') or 0 for entry in entries)
        if not runs:
            return {'ms': 0.0, 'queries': 0.0, 'records': 0.0}
        return {
            'ms': sum((entry.get('duration_ms') or {}).get('avg', 0.0) * (entry.get('runs') or 0)
                      for entry in entries) / runs,
            'queries': sum((entry.get('queries') or {}).get('avg', 0.0) * (entry.get('runs') or 0)
                           for entry in entries) / runs,
            'records': sum(entry.get('records') or 0 for entry in entries) / runs,
        }

    @staticmethod
    def _change_pct(old, new) -> float:
        if old > 0:
            return (new - old) / old * 100
        return 0.0 if new <= 0 else 100.0

    def _line_values(self, old_entries, new_entries, match_label) -> dict:
        key = (old_entries or new_entries)[0].get('key') or {}
        old = self._combine(old_entries)
        new = self._combine(new_entries)
        duration_change = self._change_pct(old['ms'], new['ms'])
        query_change = self._change_pct(old['queries'], new['queries'])
        if not new_entries:
            status = 'missing'
        elif not old_entries:
            status = 'new'
        elif duration_change > self.threshold_pct or query_change > self.threshold_pct:
            status = 'regression'
        elif duration_change < -self.threshold_pct and query_change < -self.threshold_pct:
            status = 'improvement'
        else:
            status = 'same'
        return {
            'match_key': match_label,
            'automation_name': key.get('automation_name') or '',
            'action_name': key.get('action_name') or '',
            'model': key.get('model') or '',
            'baseline_avg_ms': old['ms'],
            'current_avg_ms': new['ms'],
            'duration_change_pct': duration_change,
            'baseline_avg_queries': old['queries'],
            'current_avg_queries': new['queries'],
            'query_change_pct': query_change,
            'baseline_avg_records': old['records'],
            'current_avg_records': new['records'],
            'status': status,
        }
