# Game-level team and player stats (E5-08)

`stats.services.sync_game_stats` is registered as the `game_stats` resource and
runs after `teams`, `games` and `players`. It follows ADR 0005: narrow fact
rows keyed to `StatDefinition`, written with diff-then-upsert.

## Storage

| Model | Key | Holds |
| --- | --- | --- |
| `TeamGameStat` | `(game, team_season, stat_definition)` | One team's box-score value in one game. |
| `PlayerGameStat` | `(game, player_season, stat_definition)` | One player's box-score value in one game. |

Rows exist only for completed games. Re-syncing a game **replaces** its rows:
changed values are rewritten, and rows CFBD no longer reports are deleted, so
a stat correction flows through.

**Model integrity.** A game's box score describes what happened after kickoff.
A model (E8) may read a game's rows only for games that kicked off before the
pick it is making, and must filter on `Game.start_date`.

## Which fields are stored

`stats/services/game_stat_sources.py` maps CFBD's categories to definition
keys. A stat measures the same thing in a game as over a season, so it reuses
the seeded key (`team.total_yards`, `player.passing_yards`). Values arrive as
text: numbers are parsed, `31:22` becomes seconds, and pairs such as `12-20`
(completions and attempts) or `1/2` (field goals) split into two stats.
Averages and percentages are not stored, because they derive from the counts.
Unmapped fields are logged once per endpoint per run, never dropped silently.
Yards and points allowed are the opponent's row, not stored separately.

A player missing from the roster gets a `Player` and a `PlayerSeason` (blank
position) created from the box score, so a game's stats are never dropped.

## CFBD calls (quota-impact)

Two calls per `(season type, week)`: `/games/teams` and `/games/players`.

- **One week run:** 2 calls. It always refetches that week.
- **Whole-season run:** only weeks holding a completed game with no stored
  stats yet. A full backfill is about 2 x 16 = **32 calls per season** (15
  regular weeks plus one postseason request); a rerun with nothing new costs 0.
- **In season:** one week run per week, about 2 x 15 = **30 calls a month** at
  most. If a corrected week must be picked up later, run that week again.

Page requests never call CFBD.

For the first-sync estimate (E5-13, `season_calls`) register this resource with
32 once that parameter lands.

## Known limits

- A completed game CFBD has no box score for (some FCS versus lower-division
  games) stays "without stats", so every season run requests its week again.
- Postseason games use the week number the games sync stored.

## Unverified

Shapes come from `cfbd-python`, and the fixtures `games_teams_example.json` and
`games_players_example.json` are hand-written. Check against a real recording:
category and type names, that `/games/teams` rows carry `teamId`, that
`/games/players` rows carry `homeAway`, and that `seasonType=postseason` takes
the stored week number.
