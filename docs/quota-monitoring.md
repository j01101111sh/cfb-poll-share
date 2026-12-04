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
- `stats.snapshot_quota`, daily at 08:00 UTC, when none is under 24 hours old
  and `SYNC_ENABLED` is on.

Worst case is about 4 snapshot calls a day (about 120 a month); typical use is
1 to 2 a day.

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

## Unverified

The `/info` field names are not confirmed against a live response; the parser
tries several names and tolerates nulls. E5-11 should record a real fixture.
