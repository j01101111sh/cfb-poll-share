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

## Raw response archive

Every successful call (HTTP 200 with a JSON body) is also archived, as ADR 0005
describes, so a stat can be re-derived without spending quota.

| Model | Holds |
| --- | --- |
| `RawResponse` | One row per successful call: a one-to-one link to its `ApiCallLog` row, endpoint, `params_hash` (SHA-256 of the sorted params), the `year` param as `season`, the body's `sha256`, `fetched_at`, and a foreign key to the body. |
| `RawBody` | One row per *distinct* body: `sha256` (unique), `body_gz` (gzip bytes in a `BinaryField`) and the uncompressed size. |

- Bodies sit in their own table, so listing `RawResponse` rows never reads
  them. Two responses with the same bytes share one `RawBody`, so an unchanged
  resync adds a small `RawResponse` row and no body. (ADR 0005 words this as
  "references the latest response"; sharing by hash is the same saving and
  also covers a body that returns after a change.)
- The client writes the row after the ledger row. `raw_archive.record` runs in
  its own savepoint and swallows and logs any error, so a failed archive write
  never fails the call or the sync.
- **Failed calls.** A call that fails with a body (4xx, 5xx, 429, or a 200 that
  is not JSON) is archived too, as a `RawResponse` with `ok=False`, its
  `status_code`, `content_type` and a `truncated` flag. The API call inspector
  (`/ops/api-calls/`, and a sync run's call page) shows and offers the body. It
  exists only for diagnosis: `latest`, `ArchiveClient`, snapshots and the size
  report read `ok=True` rows only. Network errors and empty bodies (an HTTP 204)
  have nothing to store and get no row; `ApiCallLog.error` still records them.
  A failed body is cut at 64 KB. It is deleted after `RAW_ERROR_RETENTION_DAYS`
  (30), past the newest five per endpoint and params, and oldest first when the
  compressed total passes `RAW_ERROR_ARCHIVE_MAX_MB` (25). The request, and so
  the API key, is never stored.
- **Retention** (`stats.prune_raw_archive`, daily at 09:30 UTC, or
  `raw_archive.prune(season)`): the current season keeps every response. Older
  seasons, and calls with no `year` (`/conferences`), keep only the newest
  response per endpoint and params. Bodies nothing points at are deleted.
  Current-season rows stay small because the quota caps them at about 1,000 a
  month.
- **Re-deriving.** `stats.services.rederive.rederive(season, week, resources=...)`
  runs the normal resource syncs through `ArchiveClient`, which answers each
  `get` from the newest archived body and raises `ArchiveMissError` when the
  request was never archived. It makes no CFBD call and writes no `ApiCallLog`
  row. The run is a `SyncRun` of kind `rederive`; it skips the budget guard and
  the quota snapshot. Rows that did not exist before get `first_seen_at`
  (polls) from the re-derive run, not from the original fetch, so re-derive
  only to repair or extend data you already have.

### Size

`uv run python manage.py raw_archive_size [--season 2025]` prints the stored
(gzip) and uncompressed size of each season's distinct bodies.

**Measured figure: about 4 to 7 MB compressed per season.** This is the size of
real per-season snapshots (`export_cfbd_snapshot`), which hold the newest
archived body for each endpoint and params. It was not read from
`raw_archive_size` on a live sync, because a database seeded from a snapshot
has no archive rows (seeding replays recorded responses and never calls the
client). The earlier estimate was 5 to 15 MB. The recorded fixtures compress 3x
to 12x (about 5x for game payloads, 8x or more for stat tables).

Re-syncs add only bodies that changed. The current season keeps every response,
so it can grow past one snapshot's size. If a season turns out far
larger (hundreds of MB), the fallback in ADR 0005 applies: move `body_gz` to
media storage behind `raw_archive.read_body` and `record`, which callers do not
see.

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
