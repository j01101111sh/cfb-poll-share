# Player season stats (E5-09)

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
**Games played and targets are not in `/stats/player/season`.** `player.games_played`
is defined as derived and has no source yet, and CFBD has no targets stat. Both
need a decision before E6-02 (see the PR).

## Verified against a recording

`stats_player_season.json` is a real 2025 response (141,637 rows). Each row is
`season`, `playerId`, `player`, `position`, `team`, `conference`, `category`,
`statType` and `stat` (text), with no nulls. FCS conferences are included. Every
player definition's `category/statType` exists in the recording. Not defined,
so logged: `interceptions/AVG`, `kickReturns/LONG` and `puntReturns/LONG`.
