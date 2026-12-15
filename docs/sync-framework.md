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

## Units inside a resource

A resource that loops over many requests reports each one, so a resume repeats
only what failed. `context.units` (`stats/services/sync_units.py`) keeps two
fields on the run:

- `completed_units`: `{resource: [unit, ...]}`. A resuming run starts with the
  finished units of the run it resumes and skips them. A run that follows a
  success starts every unit over.
- `failed_units`: `{resource: {unit: error}}`, for this run only.

```python
for week in weeks:
    if context.units.is_done(GAME_STATS, week):
        continue
    try:
        body = context.client.get(ENDPOINT, {"week": week})
    except CfbdRequestError as error:
        context.units.mark_failed(GAME_STATS, week, str(error))
        continue
    ...store...
    context.units.mark_done(GAME_STATS, week)
failed = context.units.failed(GAME_STATS)
if failed:
    raise PartialSyncError(GAME_STATS, failed, len(weeks))
```

Only `CfbdRequestError` (a request CFBD refused for good) is a unit failure.
Quota, budget and configuration errors still stop the whole resource. A unit
must be safe to repeat. `game_stats` uses one unit per `(season type, week)`
and `game_advanced` one per game.

`SyncRun.requested_resources` stores the resources a run was asked for (null
means all), so a restart never widens a partial pick.

## Restarting a failed run

Staff see "Restart this sync" on the run page (`/ops/sync/runs/<id>/`) for a
failed full, incremental or backfill run that is the latest of its kind,
season and week. It shows the calls for the unfinished resources, then queues
`stats.restart_sync`, which calls `run_sync` for the run's own scope and
resources. Finished resources and units are skipped, so a restart never costs
more than the original run. A backfill restart covers that one season; the
backfill wizard resumes the later ones.

## `sync_completed`

`stats.signals.sync_completed` is sent after a successful run with `run`,
`season` and `weeks` (sorted weeks touched, including those carried over from a
resumed run). Receivers run via `send_robust`, so a failing one never fails the
sync. E9-01 listens for it.
