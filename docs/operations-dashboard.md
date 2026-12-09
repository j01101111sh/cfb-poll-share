# Operations dashboard

<p><img src="images/ops-dashboard-desktop.png" alt="Operations dashboard, desktop" width="640"> <img src="images/ops-dashboard-mobile.png" alt="Operations dashboard, 360 px phone" width="180"></p>

Staff open `/ops/` (the "Operations" link in the account menu) to see the health of data, quota and background jobs on one
page. Anyone else, signed in or not, gets a 404. Times are UTC.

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
