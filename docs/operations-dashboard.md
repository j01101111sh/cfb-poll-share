# Operations dashboard

<img src="images/ops-dashboard-desktop.png" alt="Operations dashboard, desktop" width="640"> <img src="images/ops-dashboard-mobile.png" alt="Operations dashboard, 360 px phone" width="180">

Staff open `/ops/` (the "Operations" link in the site navigation, which sits beside an "Admin site" link to the Django admin) to see the health of data, quota and background jobs on one
page. Anonymous visitors are sent to the login page and return afterwards; signed-in users without staff rights get a 404. Times are UTC.

| Panel | URL | Shows | Refreshes |
| --- | --- | --- | --- |
| Quota | `/ops/panels/quota/` | The guard's usage against the limit, the latest `/info` figure, our ledger count, the reset date, the burn rate and a projection to month end | 60 s |
| Sync runs | `/ops/panels/runs/` | The ten newest `SyncRun` rows: status, calls, rows, duration | 30 s |
| Worker and schedule | `/ops/panels/worker/` | Worker heartbeat age against `WORKER_HEARTBEAT_MAX_AGE_SECONDS`, and the next scheduled jobs | 30 s |
| Data quality | `/ops/panels/quality/` | Findings of the latest checked run, with a count per check (see [`data-quality.md`](data-quality.md)) | 60 s |
| Pick locking | `/ops/panels/locks/` | The last lock sweep (time and counts), the next scheduled sweep and this week's missed locks. Warns when no sweep has finished in 3 intervals, a model failed, or any lock was missed (see [`lock-sweep.md`](lock-sweep.md)) | 30 s |

The page never calls CFBD. It reads `QuotaSnapshot`, `ApiCallLog`, `SyncRun`,
`ScheduleState`, `WorkerHeartbeat`, `DataQualityFinding`, `LockSweepRun` and
`MissedLock`.

## Sub navigation

Every ops page shows the same sub nav under the title: Overview (`/ops/`), Sync and backfill (`/ops/sync/`),
API calls (`/ops/api-calls/`), Data quality (`/ops/quality/`) and Webhooks (`/ops/webhooks/`, hidden when the `webhooks`
feature is off). Detail pages (a sync run, an API call, one quality check, the webhook form) keep their section's tab
marked with `aria-current="page"`. The nav scrolls sideways on a phone. A new ops URL must be added to a tab in
`core/services/ops_nav.py`; a test fails otherwise.

## API call inspector

`/ops/api-calls/` (staff only, the API calls tab of the sub nav) lists every logged
CFBD request, newest first, 50 to a page. Filters: endpoint (contains), outcome
(any, any failure, or one outcome), season (the `year` param), sync run id, and
a UTC date range. Each row opens `/ops/api-calls/<id>/`, which shows the
request, outcome, error text and the archived response pretty-printed, with a
download of the whole body (`/ops/api-calls/<id>/body.json`). Sync run pages and
failure notifications link to the same detail pages.

Only successful calls have a body. A failed call shows its logged error, and a
successful call whose body retention pruned says so. The pages read the local
log and archive only: no CFBD calls, no quota.

## Burn-rate projection

`calls_per_day` is this month's usage (the guard's figure, which is the larger
of the ledger and the latest snapshot plus calls since) divided by the days
elapsed, measured over at least one day so a few early calls are not
extrapolated from a few hours. The projection multiplies it by the month's
length. If the budget would run out before the reset, the panel names the date.

## Partial swaps

Each panel is a template partial in `core/templates/core/ops_dashboard.html`
and polls its own URL with htmx (`hx-trigger="every 30s"`, `outerHTML`).
`HtmxTemplateView` (`core/views/htmx_partial.py`) renders the partial when
`HX-Request-Type` is `partial` and the whole page otherwise, and always sends
`Vary: HX-Request-Type` (ADR 0004). Without JavaScript the page still shows
every panel; it just does not refresh.
