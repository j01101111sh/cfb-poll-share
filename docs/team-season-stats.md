# Team season and advanced stats (E5-07)

`stats.services.sync_team_season_stats` is registered as the
`team_season_stats` resource and runs after `teams`. It follows ADR 0005: facts
are narrow rows keyed to `StatDefinition`, written with diff-then-upsert
(`stats.services.diff_upsert`).

## Storage

`TeamSeasonStat(team_season, stat_definition, value)` is unique on
`(team_season, stat_definition)`. These are latest-value snapshots: a resync
overwrites a value with CFBD's current season-to-date figure. **Models (E8)
must not read them for picks**, because they include games played after any
kickoff. A stat that disappears from the feed keeps its last value.

## CFBD calls (quota-impact)

Two per run: `/stats/season?year=` and `/stats/season/advanced?year=`. The
figures are season to date, so the call count does not depend on the week.

- Backfill or full run: 2 calls per season.
- Weekly in-season refresh (about 15 weeks): 2 x 15 = 30 calls a month
  at most, for the current season only.

Page requests never call CFBD.

## Matching and unknown fields

Both endpoints identify teams by school name only. A row is matched to the
season's `TeamSeason` by school name or alternate name (case-insensitive);
teams outside the season's FBS/FCS list are skipped and counted in the log.

A field with no live `StatDefinition` (matched on `source_endpoint` and
`source_field`; advanced metrics use dotted paths such as `offense.havoc.total`)
is logged **once per endpoint per run** as a warning and not stored. Null or
non-numeric values are skipped.

## Derived stats

`stats.services.derived_team_stats` computes the definitions flagged
`is_derived` (per-game yardage, yards per play, takeaways, turnover margin,
third-down rate, sacks and penalty yards per game) from stored values. They are
never stored, and a stat is omitted when an input is missing or the divisor is
zero.

Points per game, points allowed per game and scoring margin per game are not in
CFBD's season stats. They are derived from `Game` results (E5-05) through three
inputs, `game.games`, `game.points_for` and `game.points_against`, totalled by
`stats/services/game_totals.py` (Python) or as SQL subqueries (ranking). A game
counts when it is completed, not cancelled, has both scores and has kicked off
by the read time. A team with no counted games has no value. These games count
whatever the opponent's division, since the season stats do too.

## Unverified

Field names and shapes come from `cfbd-python`, not live responses; the
fixtures in `core/tests/fixtures/cfbd/` are hand-written. E5-11 (or a manual
recording) should confirm them, in particular `/stats/season/advanced` key
names and that `/stats/season` returns FCS teams.
