# Sync framework

One orchestrator (`stats.services.sync_orchestrator.run_sync`) runs every
resource sync the same way and records the outcome in `SyncRun`.

## Registering a resource

```python
from stats.services.sync_registry import GAMES, TEAMS, SyncContext, SyncResult, registry


def sync_games(context: SyncContext) -> SyncResult:
    games = context.client.get("/games", {"year": context.season})
    ...
    return SyncResult(rows_upserted=n, weeks=frozenset({1, 2}))


registry.register(GAMES, sync_games, depends_on=[TEAMS])
```

Resources run dependency first: teams, games, then stats, polls and lines.
Names are constants in `sync_registry`. A cycle or an unregistered dependency
raises. Do not wrap a resource in `transaction.atomic()` around CFBD calls (see
`cfbd-client.md`).

## Running

```python
run = run_sync(SyncRun.Kind.INCREMENTAL, 2026, week=3)
```

- A PostgreSQL advisory lock allows one sync at a time. A second caller gets
  `SyncAlreadyRunningError` at once and no row is written.
- A failure is recorded on the run (`status=failed`, `failed_resource`,
  `error`), not raised. Check `run.status`.
- The next call for the same kind, season and week after a failed run resumes:
  it skips `completed_resources` and starts at the failed one, linking back with
  `resumed_from`. A run left `running` by a dead process is closed as failed
  first.
- `calls_used` counts the run's `ApiCallLog` rows.

## `sync_completed`

`stats.signals.sync_completed` is sent after a successful run with `run`,
`season` and `weeks` (sorted weeks touched, including those carried over from a
resumed run). Receivers run via `send_robust`, so a failing one never fails the
sync. E9-01 listens for it.
