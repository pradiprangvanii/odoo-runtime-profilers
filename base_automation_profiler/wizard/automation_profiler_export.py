# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
import base64
import json

from odoo import fields, models
from odoo.exceptions import UserError


class AutomationProfilerExport(models.TransientModel):
    _name = 'automation.profiler.export'
    _description = 'Export Automation Profiler Data'

    export_type = fields.Selection(
        [('trace', 'Trace for a flame chart'), ('baseline', 'Baseline for a later comparison')],
        required=True,
        default='trace',
    )
    session_id = fields.Many2one('automation.profiler.session', string='Session', required=True, ondelete='cascade')
    log_ids = fields.Many2many(
        'automation.profiler.log',
        string='Rows',
        help='Export the chains of these rows only. Empty: every chain of the session.',
    )
    file = fields.Binary(readonly=True, attachment=False)
    filename = fields.Char(readonly=True)

    def action_generate(self) -> dict:
        """Build the file and show it for download in the same dialog."""
        self.ensure_one()
        stamp = fields.Datetime.now().strftime('%Y%m%d_%H%M%S')
        if self.export_type == 'trace':
            content = self._trace_content()
            filename = f'automation_trace_calltree_{self.session_id.id}_{stamp}.json'
        else:
            content = self.session_id._profiler_baseline()
            filename = f'automation_baseline_{self.session_id.id}_{stamp}.json'
        data = json.dumps(content, indent=1, sort_keys=True).encode()
        self.write({'file': base64.b64encode(data).decode(), 'filename': filename})
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _trace_content(self) -> dict:
        """Return a Trace Event file of the aggregated call trees, one track per chain."""
        logs = self.log_ids.filtered(lambda row: row.session_id == self.session_id) or self.session_id.log_ids
        if not logs:
            raise UserError(self.env._('The session has no row to export.'))
        chains = self.env['automation.profiler.log'].search([('trace_key', 'in', list(set(logs.mapped('trace_key'))))])
        children = {}
        for log in chains.sorted(lambda row: (row.execution_datetime, row.id)):
            children.setdefault(log.parent_id.id, []).append(log)
        tops = children.get(False, [])
        base = min(top.execution_datetime for top in tops)
        events = []
        for track, top in enumerate(tops, start=1):
            events.append({
                'name': 'thread_name',
                'ph': 'M',
                'pid': 1,
                'tid': track,
                'args': {'name': f'{track}: {top.entry_point or "other"}'},
            })
            start = (top.execution_datetime - base).total_seconds() * 1_000_000
            self._trace_events(top, start, top.duration_ms * 1000, track, children, events)
        return {'displayTimeUnit': 'ms', 'traceEvents': events}

    def _trace_events(self, log, start, limit, track, children, events) -> None:
        """Add the event of ``log`` at ``start`` (microseconds), at most ``limit`` long.
        Its calls follow one another from its start, in the order of their first call."""
        duration = min(log.duration_ms * 1000, limit)
        events.append({
            'name': f'{log.automation_name or self.env._("No rule")} / {log.action_name}',
            'cat': log.action_kind,
            'ph': 'X',
            'ts': round(start, 3),
            'dur': round(duration, 3),
            'pid': 1,
            'tid': track,
            'args': {
                'model': log.trigger_model,
                'records': log.record_count,
                'calls': log.call_count,
                'queries': log.sql_query_count,
                'own_time_ms': log.self_duration_ms,
                'slow': log.is_slow,
                'recursive': log.is_recursive,
                'status': log.status,
            },
        })
        cursor = start
        for child in children.get(log.id, []):
            child_duration = min(child.duration_ms * 1000, max(start + duration - cursor, 0.0))
            self._trace_events(child, cursor, child_duration, track, children, events)
            cursor += child_duration
