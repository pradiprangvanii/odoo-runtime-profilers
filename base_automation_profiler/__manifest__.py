# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

{
    'name': 'Automation Profiler',

    'summary': 'Measure time, queries and call chains of automation rules and server actions during a time window.',

    'author': 'Pradip Rangvani',
    'website': 'https://pradiprangvani.cv',
    'category': 'Technical',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'images': ['static/description/banner.png'],

    'depends': [
        'base_automation',
    ],

    'data': [
        'security/ir.model.access.csv',
        'security/automation_profiler_security.xml',
        'data/ir_config_parameter_data.xml',
        'views/automation_profiler_log_views.xml',
        'views/automation_profiler_rule_summary_views.xml',
        'views/automation_profiler_session_views.xml',
        'wizard/automation_profiler_start_views.xml',
        'wizard/automation_profiler_export_views.xml',
        'wizard/automation_profiler_compare_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
        'report/automation_profiler_compare_report.xml',
    ],

    'uninstall_hook': 'uninstall_hook',
}
