# Quota monitoring and the budget guard

The free CFBD tier allows 1,000 calls a month. `stats.services.quota_monitor`
watches it with `/info` and keeps syncs inside it.

## Snapshots

`QuotaSnapshot` stores what `/info` reported (limit, used, remaining, reset
time; any can be null) beside our own ledger count for the month. `/info` goes
through the CFBD client, so it is a logged, billable call.

- After each sync run, unless a snapshot is newer than
  `QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES` (default 6 hours). A failed snapshot
  never changes the run.
- `stats.snapshot_quota`, daily at 08:00 UTC, when the latest snapshot is older
  than `QUOTA_REFRESH_INTERVAL_DAYS` (default 7) and `SYNC_ENABLED` is on. It
  costs about 4 to 5 calls a month at the default.
- `stats.check_quota_on_create`, every 5 minutes, only when
  `QUOTA_CHECK_ON_CREATE` is on (default off): one snapshot the first time a
  key exists and no `/info` call was ever made. It ignores `SYNC_ENABLED`, and a
  failed call is not retried.
- The **Check quota now** button on the operations page (staff only, POST):
  one call, any time, ignoring the interval and `SYNC_ENABLED`.

Worst case is about 4 post-sync snapshot calls a day (about 120 a month);
typical use is 1 to 2 a day in season. Off-season, with no syncs, the weekly
refresh is about 4 to 5 calls a month.

## Reconciliation

Anything else using the key draws from the same pool. The guard's usage figure
is the larger of the ledger's month count and the latest snapshot's reported
use plus ledger calls since. A snapshot whose reported use exceeds the ledger
logs a warning.

## The guard

| Level | When | Effect |
| --- | --- | --- |
| warning | `QUOTA_WARN_PERCENT` (80) | Logged when a snapshot is taken. |
| paused | `QUOTA_PAUSE_PERCENT` (95) | The orchestrator fails any non-essential resource with `CfbdBudgetPausedError`; a later run resumes there. |

The calls above the pause percent are the reserve. A resource is essential when
registered with `registry.register(name, sync, essential=True)`; only the
game-status syncs that locking and grading need (E5 game sync) should be.
`CFBD_MONTHLY_LIMIT` (default 1000) applies until a snapshot reports the real
limit. A 429 still marks the quota exhausted and stops all calls
(`cfbd-client.md`).

## Verified against a recording

`core/tests/fixtures/cfbd/info.json` is a real 2026-12-07 response. The fields
are `patronLevel`, `tierName`, `monthlyLimit`, `remainingCalls`, `usedCalls`,
`resetAt` (an ISO 8601 UTC string, the first of the next month) plus
`sharedPool`, `products` and `features`. `parse_info` already reads
`monthlyLimit`, `usedCalls`, `remainingCalls` and `resetAt`;
`test_info_reports_the_free_tier_figures` pins this. Still unknown: how the
fields look on a paid tier, and whether `usedCalls` counts the `/info` call
itself.
