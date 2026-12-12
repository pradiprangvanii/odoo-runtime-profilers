# Automation Profiler: Setup Guide

This guide covers installing, configuring, and verifying Automation Profiler on Odoo 20.0 (Community or Enterprise). It uses no external service and requires only a user with **Administration / Settings** access. Initial setup takes about 5 minutes.

## Part A: Prerequisites

- Odoo 20.0 (Community or Enterprise).
- **Automation Rules** app installed (installed automatically if not already active).
- No extra Python packages, external servers, or third-party credentials.
- An administrator account in the **Administration / Settings** group. Only this group can see the settings, menus, sessions, log rows, and baseline comparisons.

## Part B: Installation and Configuration

### Install

1. Open **Apps**, remove the **Apps** filter, and search for **Automation Profiler**.
2. Click **Activate**.

### Settings

1. Activate developer mode.
2. Open **Settings**, **General Settings**, scroll to **Performance**, and find **Automation Profiler**.
3. Review or adjust the three settings below, then click **Save**:

| Field                | Default | What it does                                                                                             |
|----------------------|---------|----------------------------------------------------------------------------------------------------------|
| Slow Threshold (ms)  | 250     | Any rule or action run slower than this threshold is marked Slow. Set 0 to mark every measured run slow. |
| Keep Log Rows (days) | 7       | The daily clean-up deletes log rows older than this number of days. Minimum is 1.                        |
| Row Cap per Window   | 200000  | Ends an active profiling window automatically once it reaches this row count. Minimum is 1.              |

The defaults are written once on install and are kept on module upgrades. Negative thresholds, retention below 1 day, or a row cap below 1 are rejected when saving.

### Scheduled Clean-up

The module adds no separate scheduled action. Odoo's built-in daily job **Base: Auto-vacuum internal data** ships active and handles clean-up automatically by removing log rows older than **Keep Log Rows (days)** and marking expired windows as **Window expired**.

## Part C: Profiling Workflows

### Start and Stop a Profiling Window

1. In **Settings**, **General Settings**, **Performance**, click **Start Profiling**.
2. Choose **15 minutes** (default), **30 minutes**, or **60 minutes**, then click **Start**.
3. **Profiling until** displays the scheduled end time. Click **Stop Profiling** in Settings (or **Stop** on the session form) to close the window early.
4. Starting a new window automatically closes any open window first. Outside an active window, the profiler adds zero SQL queries to automation rules or server actions.

Every session records one of four stop reasons:

| Stop reason              | When it happens                                                 |
|--------------------------|-----------------------------------------------------------------|
| Stopped                  | An administrator clicked **Stop Profiling** or **Stop**.        |
| Replaced by a new window | An administrator started a new profiling window while active.   |
| Row cap reached          | The active window reached the **Row Cap per Window** limit.     |
| Window expired           | The scheduled end time passed and the daily clean-up closed it. |

### Menus and Views

All menus live under **Settings**, **Technical**, **Automation**, **Automation Profiler** (visible in developer mode to **Administration / Settings** users):

| Menu                      | Purpose                                                                                              |
|---------------------------|------------------------------------------------------------------------------------------------------|
| Slowest and Most Frequent | Pivot, graph, list, and form views sliced by rule, action, model, kind, origin, user, or day.        |
| Rule Summary              | One line per action and session ranked by total time, with runs, calls, average, p95, max, and slow. |
| Call Trees                | Top-level runs for each chain; open a row to view child calls in the **Called Actions** tab.         |
| Sessions                  | History of profiling windows with **Log Rows**, **Stop**, **Export Trace**, and **Export Baseline**. |
| Compare with Baseline     | Wizard to upload a JSON baseline file and compare it against a session on the current database.      |

You can also open **Analysis** directly from **Settings**, **General Settings**, **Performance**, **Automation Profiler**.

### Filters, Call Chains, and Recursive Rules

- Use the search filters in **Slowest and Most Frequent** or **Call Trees** to focus on **Top Rows**, **Slow**, **Recursive**, **Cascades** (chains with depth of 2 or more), **AI**, **Failed**, or **Rolled Back** runs.
- Open any log row to inspect **Open Rule** (jumps to the automation rule) and **Called Actions** (shows child actions triggered inside the same chain).
- When a rule calls itself inside its own chain, it is flagged **Recursive** and shows **Deactivate Rule** on the form. Confirming deactivation archives the rule and posts an audit note in the rule chatter.

### Trace Export

1. Open a session under **Sessions**, or select rows in **Slowest and Most Frequent** or **Call Trees**.
2. Click **Export Trace**, then click **Generate** to download the JSON trace file.
3. Load the downloaded file in Perfetto UI or the Chrome trace viewer to inspect each call chain as a flame chart.

### Baseline Export and Upgrade Comparison

1. Before an upgrade or deployment, open a representative session under **Sessions** and click **Export Baseline**, then **Generate** to save the JSON file.
2. After the upgrade, start a new profiling window and run the same business flows on the updated database.
3. Open **Compare with Baseline**, upload the saved JSON file (up to 20 MB), select the new **Session**, set **Threshold (%)** (default 25.0, must be above 0), and click **Compare**.
4. Review the comparison list (regressions appear first) and filter by **Regressions**, **Improvements**, or **New or Missing**.
5. Click **Print Upgrade Report** in the comparison header to download one PDF report listing compared counts and regressions.

## Part D: Verification Checklist

1. In developer mode, open **Settings**, **General Settings**, **Performance**: confirm **Automation Profiler** displays **Start Profiling** and **Analysis**.
2. Click **Start Profiling**, select **15 minutes**, and click **Start**: confirm the opened session is **Active** and **Settings** displays **Profiling until**.
3. Create or update a record that triggers an active automation rule.
4. Open **Settings**, **Technical**, **Automation**, **Automation Profiler**, **Slowest and Most Frequent**: confirm the rule run appears with duration, SQL queries, and record count.
5. Open **Call Trees** and open the row: confirm **Origin**, **Action Kind**, and any child calls appear.
6. Return to **Settings** and click **Stop Profiling**, then check **Sessions**: confirm the session status is **Ended** with stop reason **Stopped**.
7. Open **Rule Summary**: confirm the action appears with runs, average time, p95 time, and query counts.

## Troubleshooting

| Symptom                                      | Cause and fix                                                                                          |
|----------------------------------------------|--------------------------------------------------------------------------------------------------------|
| Automation Profiler setting or menus missing | Activate developer mode and check that the signed-in user belongs to **Administration / Settings**.    |
| No log row recorded after saving             | No profiling window is open, or no automation rule or server action ran on that record.                |
| Profiling window ended early                 | Either another window was started or **Row Cap per Window** was reached. Raise the row cap if needed.  |
| Older log rows are missing                   | **Base: Auto-vacuum internal data** deleted rows older than **Keep Log Rows (days)**. Raise retention. |
| No **Deactivate Rule** button on row         | Only rows flagged **Recursive** with a linked rule show **Deactivate Rule** to Settings admins.        |
| **Trace Key** field is hidden                | Activate developer mode to inspect the **Trace Key** field on log forms.                               |
| Baseline file rejected on compare            | Use a JSON baseline exported from Automation Profiler under 20 MB with a Threshold (%) above 0.        |

## Security Notes

- Only users in **Administration / Settings** can change profiler settings, open profiler menus, view sessions or log rows, export files, or deactivate rules.
- Log rows store only technical execution metadata: rule and action names, model name, trigger, action kind, counts, timing, SQL query counts, user, and entry point.
- No business record field values and no URL query strings are ever recorded. Path segments that look like tokens are masked before storage.
- Exported trace files and baseline JSON files hold the same technical metadata as the profiler tables and should be handled as technical diagnostic logs.
