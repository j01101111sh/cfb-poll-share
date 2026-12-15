# Player season stats

`stats.services.sync_player_season_stats` is registered as the
`player_season_stats` resource and runs after `players`. It follows ADR 0005:
narrow fact rows keyed to `StatDefinition`, written with diff-then-upsert.

## Storage

`PlayerSeasonStat(player_season, stat_definition, value)` is unique on
`(player_season, stat_definition)`. These are latest-value snapshots: a resync
overwrites a value with CFBD's current season-to-date figure. **Models (E8) must
not read them for picks.** A stat that disappears from the feed keeps its last
value.

## CFBD calls (quota-impact)

One per run: `/stats/player/season?year=` with no `team`, which returns every
player. The figures are season to date, so the count does not depend on the week.
While `FEATURE_PLAYER_STATS` is off (the default) the sync makes no call and writes
nothing; stats stored while it was on are kept (docs/runtime-settings.md).

- Backfill or full run: 1 call per season.
- Weekly in-season refresh (about 15 weeks): at most 15 calls a month, current
  season only.

Page requests never call CFBD.

## Matching

Each row names a CFBD `playerId` and a `team` school. It is matched to the
`PlayerSeason` the players sync stored (id plus school or alternate name). A row
with no roster row, for example a transfer's other team, is skipped and counted
in a warning: the roster sync owns who played where. A `<category>/<statType>`
with no live `StatDefinition` is logged once per run and not stored. `stat` is a
string and may hold thousands separators (`"1,204"`); non-numeric values are
skipped.

## Qualifier inputs (for E6-02)

Pass attempts, rushing carries, receptions, field goal attempts, punts and
returns are ordinary stored stats, so minimums read them from this table.
**Games played and targets are not in `/stats/player/season`.** CFBD has no
targets stat. `player.games_played` is not stored; the leaderboard service
counts the distinct games in which a player has box-score rows
(`stats/services/leaderboard.py`).

## Verified against a recording

`stats_player_season.json` is an anonymized, synthetic response in the shape of the real 2025 one (see `core/tests/fixtures/cfbd/README.md`). Each row is
`season`, `playerId`, `player`, `position`, `team`, `conference`, `category`,
`statType` and `stat` (text), with no nulls. FCS conferences are included. Every
player definition's `category/statType` exists in the recording. `interceptions/AVG` is stored as
`player.interception_return_average`, like the other return averages. Not
defined, so logged: `kickReturns/LONG` and `puntReturns/LONG`.
