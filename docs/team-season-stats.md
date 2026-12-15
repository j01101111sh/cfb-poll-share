# Team season and advanced stats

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

Three per run: `/stats/season?year=`, `/stats/season/advanced?year=` and
`/ratings/sp?year=` (SP+ ratings, added for strength of record, ADR 0008). The
figures are season to date, so the call count does not depend on the week.

- Backfill or full run: 3 calls per season.
- Weekly in-season refresh (about 15 weeks): 3 x 15 = 45 calls a month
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

## Verified against a recording

Recorded 2025 responses (`stats_season.json`, `stats_season_advanced.json`):

- Both endpoints return **FBS teams only** (136 teams, FBS conferences). FCS
  teams get no team season stats from CFBD; they appear on leaderboards only
  through game-derived stats.
- `/stats/season` sends long rows (`statName`, `statValue`), 63 names per team.
  Each stat also comes as `<name>Opponent`; the ones that matter are stored as
  `team.opp_*` (see below).
- `/stats/season/advanced` sends nested objects (`offense`, `defense`) with 79
  leaf keys per team. Every advanced definition names a key that exists
  (`test_advanced_definitions_name_real_keys`). CFBD's own typo
  `totalOpportunies` is sent, so the definition uses that spelling.
- The definitions `kickingPoints` and `passesDeflected` name `stats/season`,
  but CFBD does not send them there (they exist in `/games/teams`); they stay
  empty at season level.

## Opponent stats and extra advanced fields

Every `<name>Opponent` field CFBD sends that has an own-side stat is stored as
`team.opp_<name>` (for example `team.opp_pass_attempts`, `team.opp_turnovers_lost`).
Polarity is the opposite of the own-side stat. The older `*_allowed` stats keep
their names. Several are the same number as another team's own stat, seen from
the other side (opponent interceptions are this team's interceptions thrown);
they are stored anyway so no field is logged as unmapped. Per-game ratios of
these stay SQL expressions and are not stored.

The advanced endpoint's remaining fields are stored for offense (`team.off_*`)
and defense (`team.def_*`): line, second-level and open-field yard totals,
standard and passing downs explosiveness and play share, pass and rush play
share, pass and rush total PPA (plus `team.def_passing_downs_total_ppa`),
average predicted points of field position and scoring opportunities. Play
shares are neither good nor bad, so they sort high first on both sides. Season
total PPA stats use the wider range in `stats/services/stat_ranges.py`.

## Records, schedule strength and strength of record (E14-06)

Defined in [ADR 0008](adr/0008-strength-of-schedule-and-record.md). Wins,
losses, win percentage and strength of schedule (`team.wins`, `team.losses`,
`team.win_pct`, `team.strength_of_schedule`) are derived from counted games
like points per game, through the `game.wins`, `game.losses`, `game.win_credit`
and `game.opp_win_pct` inputs in `stats/services/game_totals.py`, and rank in
SQL. Strength of record (`team.strength_of_record`, lower is better) is built
from the stored `team.sp_rating` in `stats/services/strength_of_record.py`,
computed per season and passed to the database as constants. SP+ is a snapshot:
as-of-week rankings list these stats as unavailable. Schedule strength costs
one extra query on the leaderboard (it reads the opponents' games).
