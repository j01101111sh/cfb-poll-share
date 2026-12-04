# CFBD client and call ledger

All CollegeFootballData traffic goes through `stats.services.cfbd_client`.
Page requests never use it; only background syncs do.

```python
from stats.services.cfbd_client import build_client

with build_client(sync_run_id=run.pk) as client:
    games = client.get("/games", {"year": 2026, "week": 1})
```

`build_client` reads the key from the `CFBD_API_KEY` runtime setting and raises
`CfbdNotConfiguredError` when it is empty. The key is sent as a bearer token,
registered for log redaction, and never stored.

## Ledger

Every HTTP attempt writes an `ApiCallLog` row: endpoint, query params, status,
outcome, attempt number, duration, response bytes and the `SyncRun` it belongs to (a nullable foreign key, kept as null if the run is pruned). Retries are separate rows because each one
counts against the quota. `cfbd_quota.calls_this_month(now)` counts them.

## Failure rules

| Result | What happens |
| --- | --- |
| 5xx, timeout, connection error | Retried with doubling backoff, up to `CFBD_MAX_RETRIES`. |
| 429 | Never retried. The quota is stored as exhausted until `Retry-After`, else the start of next month (UTC). Later calls raise `CfbdQuotaExhaustedError` without sending anything. |
| Other 4xx, body that is not JSON | Raised at once as `CfbdRequestError`. |

The exhausted state lives in the database (`CfbdQuotaState`), so restarts do not
forget it. `cfbd_quota.clear_exhausted()` resets it by hand.

Do not call the client inside a `transaction.atomic()` that may roll back: the
ledger rows would roll back with it.

## Settings

`CFBD_BASE_URL`, `CFBD_TIMEOUT_SECONDS`, `CFBD_MAX_RETRIES` and
`CFBD_RETRY_BACKOFF_SECONDS` (see `.env.example`).
