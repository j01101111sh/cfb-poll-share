# Leaderboards

`stats/services/leaderboard.py` answers every leaderboard request (E6-01).
Build a `LeaderboardQuery` and call `run_leaderboard`; it returns a
`LeaderboardPage` of `LeaderboardRow` dataclasses.

- **Inputs:** entity (`team` or `player`), season year, sort stat, columns
  (`stat_keys`), filters (conference, division, and position for players), an
  optional qualifier, direction, page and page size (at most 500).
- **Ranks:** SQL window functions over the whole filtered cohort, with standard
  competition ties (1, 2, 2, 4). Rank 1 is always the best value as
  `StatDefinition.higher_is_better` defines it. `direction` defaults to best
  first and only changes the listing order, never the ranks.
- **Percentile:** 0 (worst) to 100 (best) in the cohort.
- **Cost:** three queries per page (definitions, ranked rows, column values),
  however large the page.
- **Qualifier:** `QualifierFilter(stat_key, minimum)` drops entities below the
  minimum of a sample stat. With `include_unqualified=True` they are listed
  after the ranked rows instead, with `rank=None`, `percentile=None` and
  `qualified=False`; ranks and percentiles cover qualified rows only, and
  `total` counts every listed row. `player.games_played` is a valid qualifier
  stat on player boards (distinct games with box-score rows).
- **Derived stats:** derived team stats rank like stored ones. Each is defined
  once, as an expression in `derived_team_stats.EXPRESSIONS`; Python evaluates
  it for shown columns and `derived_sql.py` turns the same expression into SQL
  for ranking. A test checks the two agree for every expression. A team season
  with a missing input or a zero divisor has no value and is not ranked.
- **Limits:** derived stats whose inputs are not stored per team season (points
  per game, scoring margin, which come from game results) cannot be ranked yet.
  Derived player stats (such as `player.games_played`) show as `None`.

## Minimum samples (E6-02)

`stats/services/qualifiers.py` turns a stat's `sample_basis` and
`default_qualifier_minimum` into a `QualifierFilter`:

- `resolve_qualifier(definition, season, minimum=None)` returns a
  `ResolvedQualifier` (the filter plus basis, effective minimum, full-season and
  scaled defaults, and whether the user changed it) or None when there is no
  minimum.
- **Sample stat by basis.** Teams: games `team.games`, plays `team.off_plays`
  (`team.def_plays` for `team.def_*` and `yards_per_play_allowed`). Players:
  pass attempts `player.passing_attempts`, rush attempts `player.rushing_carries`,
  receptions `player.receiving_receptions` (CFBD has no targets), field goal
  attempts, punts, returns (`kick_returns`, or `punt_returns` for punt return
  average), games `player.games_played`.
- **Scaling.** The default is a full-season sample. It is multiplied by
  `season_progress`: the most `team.games` any team has stored, over
  `FULL_SEASON_GAMES` (12), capped at 1, and rounded up. Six of twelve games
  halves a 100-attempt minimum to 50.
- **User minimum.** The filter bar's value is used as given (not scaled); 0 turns
  the minimum off. The bar should start from `scaled_default`.
- Defaults live in `stats/data/stat_definitions.json`: team rates 300 plays or 6
  games, player rates as before. Edit the file to tune them.
