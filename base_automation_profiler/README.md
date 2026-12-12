# Automation Profiler

Measure the time, the SQL queries and the call chains of automation rules and server actions during a time window you choose. Find the slow rule, the rule that runs too often and the chain where one rule starts the next.

## Why it is needed

- **Rule-level attribution**: Odoo's built-in `ir.profile` measures an entire HTTP request, not which automation rule or server action inside a save took the time or SQL queries.
- **Cascade and loop visibility**: one save can trigger a chain of rules across models or a rule that calls itself; call trees show parent-to-child execution, own time, and recursion.
- **Upgrade regression checks**: comparing performance before and after an Odoo upgrade or module release needs a saved baseline and automatic regression sorting, not guesswork.
- **Production safety**: always-on logging slows users down; timed windows add zero SQL queries when closed and write rows on a separate cursor after commit.

## Features

- **Profiling window**: start a window of 15, 30 or 60 minutes in Settings, or stop it early; outside a window the module adds no query.
- **One row per rule and action**: a batch of 500 records gives one row with 500 records and 500 calls, not 500 rows.
- **Call trees**: a rule started by another rule shows below it, with its own time, own queries, call depth, chain depth and start offset.
- **Recursion and cascades**: a rule that runs again in its own chain is marked recursive; chains of two levels or more show under the Cascades filter.
- **Failure and rollback status**: captures Done, Failed, and Rolled Back outcomes without interfering with the business transaction.
- **Action kind and origin**: classifies Python Code, Update/Create/Duplicate Record, Multi Actions, Webhook, Message/Activity, AI Agent and AI Update, and tracks Studio, Module or Manual origin.
- **Entry point and privacy**: records the scheduled action or URL path without query strings, masks path tokens as `<token>`, and stores no record field values.
- **Slow flag**: a run above the threshold (250 ms by default) is marked slow.
- **Analysis**: pivot and graph by rule, action, model, kind, trigger, origin, user, session or day.
- **Trace export**: export a JSON trace file for Perfetto UI or the Chrome trace viewer for a full session or selected rows, one track per chain.
- **Rule summary**: one line per action and session, ranked by total time, with runs, calls, records, average, p95, longest time, queries and slow runs.
- **Recursive rules**: a row marked recursive has Open Rule and Deactivate Rule. Deactivate asks first, needs Settings access and notes who did it on the rule.
- **Baseline compare**: export a baseline before an upgrade, record the same actions after it and see regressions above 25 % across three match tiers.
- **Upgrade report**: print the compare as one PDF with the counts and the regressions, for the upgrade ticket.
- **Test helper**: `assertAutomationBudget` fails a test when a rule goes over its time or query budget, with `AUTOMATION_BUDGET_MS_FACTOR` support for CI.
- **Retention and cleanup**: the daily clean-up deletes rows older than 7 days, closes expired windows, and an uninstall hook removes runtime window parameters.
- **Admin-only access**: only users in Administration / Settings can open menus, sessions, log rows, or comparisons.

## Configuration

1. Activate the developer mode.
2. Open Settings, General Settings, Performance.
3. Set the slow threshold, the retention in days and the row cap of one window.

The row cap (200000 by default) ends a window early when it has written that many rows.

All settings, defaults, menus and setup steps are in [docs/SETUP.md](docs/SETUP.md).

## Usage

1. In Settings, Performance, click Start Profiling and pick 15, 30 or 60 minutes.
2. Use the database as usual, or run the slow flow.
3. Open Settings, Technical, Automation, Automation Profiler, Slowest and Most Frequent.
4. Open Call Trees to see which rule started which, then export a trace to see the chain as a flame chart.
5. Click Stop Profiling in Settings, or let the window end by itself.

## Baseline compare

1. Before the upgrade, open the session and click Export Baseline.
2. After the upgrade, record a window with the same actions on the new database.
3. Open Compare with Baseline, upload the file and pick the new session.
4. Regressions show first. A line is a regression when time or queries grow above the threshold.
5. Click Print Upgrade Report for one PDF: rules compared, regressions, improvements, new and missing, then each regression with old and new time and queries.

Rules match on external ID first, then on rule ID and names, then on model and names.

## Test helper

Add `AutomationBudgetMixin` from `odoo.addons.base_automation_profiler.tests.common` to a test class, then wrap the code under test in `with self.assertAutomationBudget(max_ms=250, max_queries=30):`. The block needs no profiling window and writes no row. Set the environment variable `AUTOMATION_BUDGET_MS_FACTOR` to give slow CI machines more time.

## Overhead

Measured on Odoo 19.0 with a test that writes one field on 100 contacts while one rule runs on save (median of 5 writes).

- Capture code bypassed: same queries as installed, 1,077 ms.
- Module installed, no window open: same queries as bypassed, 2,670 ms.
- Window open: 2,876 ms.

The times on Odoo 19.0 come from one run of the full test suite on a shared machine, so they vary more than the query counts. The query count is the figure to rely on.

With no window open the module runs no extra query: the window check reads a cached parameter. The time difference stays within the spread between runs. The test `test_batch_write_no_window_adds_no_query` checks the query count on every run.

## Compared with other apps

- Odoo `ir.profile` (core, developer mode): measures Python and SQL per HTTP request, with no split per rule or server action, no call chain, and no baseline compare.
- Performance Profiler & Slow-Query Console (House of Apps): measures requests, queries, scheduled actions and locks, with no per-rule split and no upgrade compare.

This module answers one question: which automation rule or server action costs the time, and which rule started it.

## Limits

- A rule that runs again on many records in one chain shows as one row per place in the chain, with the calls added up.
- A run inside a savepoint that rolled back shows Done when the transaction itself committed.
- An AI agent runs after the save; its row measures only the queuing of the job.
- An AI Update action calls the AI model during the save, so its row includes the time of that call.
- The trace merges repeated calls, so it shows the call tree, not the exact timeline.
- Only administrators (Settings access) see the menus and the rows.
- Deactivate Rule posts its note in the chatter of the rule.

## Technical

- Depends on `base_automation`.
- Hooks: `base.automation._process` opens a rule scope; `ir.actions.server._run` measures each action call.
- Rows are written after the business transaction ends, on a second cursor. A profiler error never stops the business call.
- Models: `automation.profiler.session`, `automation.profiler.log`, the SQL view `automation.profiler.rule.summary`, and the dialogs `automation.profiler.start`, `automation.profiler.export`, `automation.profiler.compare`.

## License

LGPL-3.0 or later.
