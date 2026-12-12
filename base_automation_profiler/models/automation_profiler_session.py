# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).
from datetime import timedelta

from odoo import api, fields, models, release
from odoo.exceptions import UserError


class AutomationProfilerSession(models.Model):
    _name = 'automation.profiler.session'
    _description = 'Automation Profiler Session'
    _explanation = (
        'One record per profiling window an administrator opens. It holds the window times, who opened it, why it '
        'ended and how many log rows it wrote. Only the newest window can be open; starting a new one ends it.'
    )
    _order = 'id desc'

    _dates_check = models.Constraint(
        'CHECK(date_planned_end > date_start)',
        'The window must end after it starts.',
    )
    _row_count_check = models.Constraint(
        'CHECK(row_count >= 0)',
        'The row count cannot be negative.',
    )
    _row_cap_check = models.Constraint(
        'CHECK(row_cap > 0)',
        'The row cap must be positive.',
    )

    name = fields.Char(required=True, readonly=True)
    user_id = fields.Many2one(
        'res.users',
        string='Started By',
        required=True,
        readonly=True,
        ondelete='restrict',
        default=lambda self: self.env.user,
    )
    date_start = fields.Datetime(string='Start', required=True, readonly=True)
    date_planned_end = fields.Datetime(string='Planned End', required=True, readonly=True)
    date_end = fields.Datetime(string='End', readonly=True)
    stop_reason = fields.Selection(
        [
            ('stopped', 'Stopped'),
            ('replaced', 'Replaced by a new window'),
            ('row_cap', 'Row cap reached'),
            ('expired', 'Window expired'),
        ],
        readonly=True,
    )
    state = fields.Selection(
        [('active', 'Active'), ('ended', 'Ended')],
        compute='_compute_state',
        search='_search_state',
    )
    row_count = fields.Integer(string='Rows', default=0, readonly=True)
    row_cap = fields.Integer(required=True, readonly=True)
    log_ids = fields.One2many('automation.profiler.log', 'session_id', string='Log Rows')
    log_count = fields.Integer(compute='_compute_log_count')

    @api.depends('date_end', 'date_planned_end')
    def _compute_state(self) -> None:
        now = fields.Datetime.now()
        for session in self:
            open_window = not session.date_end and session.date_planned_end and session.date_planned_end > now
            session.state = 'active' if open_window else 'ended'

    @api.model
    def _search_state(self, operator, value):
        if operator not in ('in', 'not in'):
            return NotImplemented
        active = fields.Domain('date_end', '=', False) & fields.Domain('date_planned_end', '>', fields.Datetime.now())
        wants_active = 'active' in value
        wants_ended = 'ended' in value
        if operator == 'not in':
            wants_active, wants_ended = not wants_active, not wants_ended
        if wants_active and wants_ended:
            return fields.Domain.TRUE
        if wants_active:
            return active
        if wants_ended:
            return ~active
        return fields.Domain.FALSE

    def _compute_log_count(self) -> None:
        counts = dict(self.env['automation.profiler.log']._read_group(
            [('session_id', 'in', self.ids)], ['session_id'], ['__count'],
        ))
        for session in self:
            session.log_count = counts.get(session, 0)

    @api.model
    def _get_active_session(self):
        """Return the session of the open window, or an empty recordset."""
        params = self.env['ir.config_parameter'].sudo()  # sudo: the window state is a system parameter
        active_until = params.get_str('base_automation_profiler.active_until')
        if not active_until or active_until <= fields.Datetime.to_string(fields.Datetime.now()):
            return self.browse()
        session = self.browse(params.get_int('base_automation_profiler.session_id')).exists()
        return session.filtered(lambda window: window.state == 'active')

    @api.model
    def _start_window(self, minutes) -> 'AutomationProfilerSession':
        """End the open window as replaced, then open a new one of ``minutes`` minutes."""
        if minutes not in (15, 30, 60):
            raise UserError(self.env._('A profiling window lasts 15, 30 or 60 minutes.'))
        self._get_active_session()._end_window('replaced')
        params = self.env['ir.config_parameter']
        now = fields.Datetime.now()
        date_end = now + timedelta(minutes=minutes)
        session = self.create({
            'name': self.env._('Window of %(start)s (%(minutes)s min)', start=fields.Datetime.to_string(now),
                               minutes=minutes),
            'date_start': now,
            'date_planned_end': date_end,
            'row_cap': max(params.get_int('base_automation_profiler.row_cap', 200000), 1),
        })
        params.set_int('base_automation_profiler.session_id', session.id)
        params.set_str('base_automation_profiler.active_until', fields.Datetime.to_string(date_end))
        return session

    def _end_window(self, reason) -> None:
        """Close the sessions in ``self`` with ``reason`` and switch capture off when one of them is open."""
        sessions = self.filtered(lambda window: not window.date_end)
        if not sessions:
            return
        params = self.env['ir.config_parameter']
        if params.get_int('base_automation_profiler.session_id') in sessions.ids:
            params.set_str('base_automation_profiler.active_until', False)
        sessions.write({'date_end': fields.Datetime.now(), 'stop_reason': reason})

    def action_stop(self) -> None:
        """End the open window now."""
        self.check_access('write')
        self._end_window('stopped')

    def action_open_logs(self) -> dict:
        """Open the analysis of this session."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'base_automation_profiler.action_automation_profiler_log_analysis',
        )
        action['domain'] = [('session_id', '=', self.id)]
        action['context'] = {'search_default_filter_top': 1}
        return action

    def action_export_baseline(self) -> dict:
        """Open the export dialog for a baseline file of this session."""
        return self._open_export('baseline')

    def action_export_trace(self) -> dict:
        """Open the export dialog for a trace file of this session."""
        return self._open_export('trace')

    def _open_export(self, export_type) -> dict:
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Export'),
            'res_model': 'automation.profiler.export',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_export_type': export_type, 'default_session_id': self.id},
        }

    def _profiler_baseline(self) -> dict:
        """Return the baseline file content of this session."""
        self.ensure_one()
        return {
            'format': 'automation_profiler_baseline',
            'format_version': 1,
            'odoo_version': release.series,
            'exported_at': fields.Datetime.to_string(fields.Datetime.now()),
            'session': {
                'name': self.name,
                'date_start': fields.Datetime.to_string(self.date_start),
                'date_end': fields.Datetime.to_string(self.date_end or self.date_planned_end),
            },
            'entries': self._profiler_baseline_entries(),
        }

    def _profiler_baseline_entries(self) -> list:
        """Return one entry per rule, action and trigger of this session, with averages per log row."""
        self.ensure_one()
        groups = self.env['automation.profiler.log']._read_group(
            [('session_id', '=', self.id)],
            ['automation_id', 'server_action_id', 'automation_name', 'action_name', 'trigger', 'trigger_model'],
            ['__count', 'call_count:sum', 'record_count:sum', 'duration_ms:avg', 'duration_ms:max',
             'sql_query_count:avg', 'sql_query_count:max'],
        )
        automations = self.env['base.automation'].union(group[0] for group in groups)
        xmlids = automations.with_context(active_test=False).get_external_id()
        entries = []
        for group in groups:
            automation, action, automation_name, action_name, trigger, model = group[:6]
            runs, calls, records, avg_ms, max_ms, avg_queries, max_queries = group[6:]
            entries.append({
                'key': {
                    'xmlid': xmlids.get(automation.id) or '',
                    'automation_id': automation.id or 0,
                    'automation_name': automation_name or '',
                    'action_id': action.id or 0,
                    'action_name': action_name or '',
                    'model': model or '',
                    'trigger': trigger or '',
                },
                'runs': runs,
                'calls': calls,
                'records': records,
                'duration_ms': {'avg': round(avg_ms or 0.0, 3), 'max': round(max_ms or 0.0, 3)},
                'queries': {'avg': round(avg_queries or 0.0, 3), 'max': max_queries or 0},
            })
        return entries

    @api.autovacuum
    def _gc_expired_sessions(self) -> None:
        """Close the sessions whose window passed its planned end without a stop."""
        expired = self.sudo().search([  # sudo: the daily clean-up runs for every database user
            ('date_end', '=', False),
            ('date_planned_end', '<=', fields.Datetime.now()),
        ])
        expired._end_window('expired')
