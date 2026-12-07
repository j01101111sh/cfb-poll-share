# Historical backfill

Earlier seasons are opt-in because each one spends CFBD calls from the monthly
quota. The backfill prices them first, runs only after confirmation, and never
spends the reserve kept for locking and grading.

```
uv run python manage.py cfbd_backfill --seasons 2022-2025 --dry-run
uv run python manage.py cfbd_backfill --seasons 2022-2025          # asks to confirm
uv run python manage.py cfbd_backfill --seasons 2022-2025 --yes    # no prompt
uv run python manage.py cfbd_backfill --seasons 2022-2025 --status
```

`--seasons` takes `2023`, `2022-2025` or `2021,2023-2024`; seasons run from 2000
to the current one, newest first. `--foreground` runs in the terminal instead of
the worker.

## The plan

`stats.services.backfill.build_plan(seasons)` returns a `BackfillPlan`: per
season, each resource's calls (its `season_calls` in the sync registry) plus one
`/info` snapshot, beside this month's quota. The dry run prints it. The admin
wizard (E12-03) reuses `build_plan`, `run_backfill` and `progress` directly.

Seasons already loaded (a succeeded full or backfill run) cost nothing. Rough
size once box scores land: about 45 to 50 calls per season.

## The reserve

Spendable calls are `CFBD_MONTHLY_LIMIT * QUOTA_PAUSE_PERCENT / 100` minus calls
used this month (the same figure the budget guard uses). The calls above that
are the reserve. A plan that does not fit is refused. While running, each season
is priced again just before it starts and is not started if it cannot finish
within the spendable calls, so no season is left half loaded because of the
reserve. The orchestrator's budget guard stays on as a backstop.

## Background and progress

A confirmed run enqueues the `stats.backfill` task (JSON seasons only) for the
worker. Each season is a `backfill` `SyncRun`, so progress shows on the ops
page, and `--status` prints each season as `pending`, `running`, `failed` or
`loaded` with its finished resources.

## Progress bars

`--foreground` draws a progress bar fed from `SyncRun`: resources finished over
resources to run across all seasons, the item in progress, elapsed time and a
rough ETA. The orchestrator tells an optional `on_update` observer when a run
starts and after each resource; the command then re-reads `SyncRun` through
`backfill.backfill_progress`. When stdout is not a terminal (CI, a pipe, a
redirect) it prints a plain line every 15 seconds instead, with no control
characters. The bar goes to the command's output, never the log file.
`export_cfbd_snapshot` and `seed_dev_data` use the same reporter
(`core/services/progress_bar.py`, standard library only).

On `/ops/sync/` the "Running now" panel shows the same progress as a
`role="progressbar"` bar (`ui/progress_bar.html`, a native `<progress>`, so no
inline style), plus each resource as done, running or waiting. htmx refreshes
it every 5 seconds. None of this calls CFBD.

## Resuming

A failed or interrupted season is resumed by running the same command again:
the orchestrator starts a new run that skips resources the failed run finished,
and the plan prices only what is left. A failure stops the remaining seasons.

## Quota impact

Calls per run are the plan total (7 per season today). Calls per month: only
when someone runs it; there is no schedule. Page requests never call CFBD.
