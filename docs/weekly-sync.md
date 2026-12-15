# Weekly in-season syncs

Two recurring tasks keep a season current after the first sync. Neither calls
CFBD to find out whether it should: both read the stored games.

## Weekly sync (`stats.weekly_sync`)

The task ticks hourly. A weekly slot is the weekday and hour set by
`SYNC_WEEKLY_WEEKDAY` (default 2, Wednesday) and `SYNC_WEEKLY_HOUR_UTC`
(default 9). Once the latest slot has passed and the season is under way, the
task runs these steps (kind `incremental`), each at most once per slot:

| Step | Scope | Resources |
| ---- | ----- | --------- |
| Finished week | latest regular-season week with a completed game | games, polls, ratings, team season stats, player season stats, game stats |
| Prior week | the week before it, if it has games | games, game stats (corrections) |
| Upcoming week | the next week with games | lines |

When every regular-season game is finished, one season-wide run replaces the
three (CFBD's week filter only reaches the regular season): games, polls, lines,
ratings, season stats and game stats.

A failed step stops the rest and is retried on later hourly ticks, resuming at
the failed resource, up to 3 failures per slot. If the worker was down at the
slot, the sync runs when it is back.

## Game-day status sync (`stats.status_sync`)

The task ticks every 5 minutes. A game is being played from 1 hour before
kickoff to 6 hours after, until a sync sees it completed. While any is, and
`SYNC_STATUS_INTERVAL_MINUTES` (default 30) has passed since the last status run
started, it runs a games-only sync (kind `status`) for that week: 1 call. The
games resource is essential, so it still runs when the budget guard has paused
the rest. The interval is rounded up to a multiple of the tick.

## Out of season

The season window is a week before the first stored kickoff to 3 days after the
last. Outside it, and with no stored games, neither task calls CFBD. The daily
quota snapshot (E5-16) is a separate task and still makes one `/info` call a
day.

## CFBD calls

With `FEATURE_PLAYER_STATS` off (the default) the player stats and the player half of
game stats are left out, 3 calls fewer a week. Per weekly sync about 17: games 1, polls 1, ratings 4, team stats 2, player stats 1, game
stats 2, prior games 1, prior game stats 2, lines 1, plus 1 for the post-sync
quota snapshot. Status: 1 per run. Resources declare their per-week cost with
`registry.register(..., week_calls=N)`; the default is 1.

The ops dashboard quota panel shows the projection for a peak in-season month:
4.35 weekly syncs, 14 game hours a week at the status interval, and quota
snapshots. With the defaults that is about 290 calls, 29% of the free tier;
15-minute status syncs raise it to about 390. The assumptions are constants in
`stats/services/sync_projection.py`.
