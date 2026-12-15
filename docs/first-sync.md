# First sync

A fresh install has no data. The first time a CFBD key is usable and no sync
has ever run, the app loads the current season by itself.

## Which season is "current"

`stats.services.season.current_season()`: January to July map to the previous
calendar year (the January bowl games and playoff belong to the season that
started in the fall), August to December to the calendar year. The date is UTC.

## What starts it

The `stats.first_sync` task runs every 5 minutes on the scheduler. It does
nothing (no calls, one cheap query) unless all of these hold:

- `SYNC_ENABLED` is on.
- A `CFBD_API_KEY` is set, from the environment or the admin.
- The `SyncRun` table is empty.

So it fires within 5 minutes of the key first appearing, whichever way it was
set. Any run, even a failed one, ends the "first": a bad key or a spent quota is
not retried every 5 minutes. A failed first run is resumed by the next sync of
that season (E5-14), or by running a sync from the ops page.

## Scope and cost (quota-impact)

`CFBD_BACKFILL_SEASONS` (default 1) is how many seasons it loads, counting the
current one. 1 loads only the current season; 3 adds the two before it. The
current season runs as a `full` sync and older ones as `backfill` syncs, newest
first, and a failed run stops the rest.

Before spending anything it logs the estimate. Each resource declares its
full-season calls (`registry.register(..., season_calls=N)`, default 1):

| Resource            | Calls per season |
| ------------------- | ---------------- |
| `teams`             | 2                |
| `games`             | 2                |
| `team_season_stats` | 2                |
| quota snapshot      | 1                |

With `FEATURE_PLAYER_STATS` off (the default) the player resources add no calls and
`game_stats` makes half its calls, so the estimate leaves them out; turning it on
adds 18 calls per season (roster 1, player season stats 1, player box scores 16).

That is 7 calls for the default single season, about 0.7% of the free 1,000 a
month. Each extra backfill season adds the same. Register a new resource with
its real `season_calls` so the estimate stays honest. Page requests never call
CFBD; only this task does.

For seasons beyond `CFBD_BACKFILL_SEASONS`, see [`backfill.md`](backfill.md).
