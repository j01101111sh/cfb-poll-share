# Game-level team and player stats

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
Those fields are listed in `IGNORED_TEAM_GAME_FIELDS` (`yardsPerPass`,
`yardsPerRushAttempt`) and `IGNORED_PLAYER_GAME_TYPES` (`AVG`, `PCT`, `QBR`; a
single game's QBR is a rate that cannot be added across games), so the sync
skips them without a warning. Any other unmapped field is logged once per
endpoint per run, never dropped silently, so a warning means CFBD added a field.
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

The resource is registered with `season_calls=32` for the first-sync estimate
(E5-13). Half of that, 16 calls a season and 1 per week, is `/games/players`.

**Player stats off.** While `FEATURE_PLAYER_STATS` is off (the default) the sync
fetches only `/games/teams`: **16 calls per season, 1 per week run, about 15 a
month in season**. It writes no `PlayerGameStat` rows and creates no `Player` or
`PlayerSeason` rows. Player rows stored earlier are kept. Weeks synced while it
was off have team stats, so a later whole-season run skips them; run each week
you want player box scores for as a week run after turning it on.

## Known limits

- A completed game CFBD has no box score for (some FCS versus lower-division
  games) stays "without stats", so every season run requests its week again.
- Postseason games use the week number the games sync stored.

## Verified against a recording

From `games_teams_2025_week1.json`, `games_teams_2025_postseason1.json` and
`games_players_2025_week1.json`:

- `/games/teams` rows carry `teamId`, `team`, `homeAway`, `points` and a `stats`
  list of `{category, stat}` with every value as text (`"16-21"`,
  `"35:33"`). `/games/players` rows carry `team` and `homeAway` but no `teamId`;
  players are `{id, name, stat}` under `categories[].types[]`.
- Every key in `TEAM_GAME_STATS` and `PLAYER_GAME_STATS` is a real category or
  type (`test_game_stat_maps_name_real_categories`). Real names that
  were first left unmapped (`defensiveTDs`, `interceptionTDs`,
  `interceptionYards`, `qbHurries`, `tackles`, `totalFumbles` and the
  kick and punt return `LONG` types) are now stored; the averages, `PCT` and
  `QBR` are ignored on purpose.
- `seasonType=postseason&week=1` returned all 50 postseason games, matching
  the `week` 1 that `/games` gives them.
- Efficiency stats (PPA, success rate, havoc) are not in `/games/teams`; the optional `game_advanced` sync loads them (`docs/game-efficiency.md`). Re-syncing a week's box scores leaves those rows alone.
