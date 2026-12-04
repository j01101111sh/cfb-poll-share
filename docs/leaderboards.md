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
  minimum of a sample stat. Choosing the stat and minimum from a stat's
  `sample_basis` is E6-02.
- **Derived stats:** derived team stats rank like stored ones. Each is defined
  once, as an expression in `derived_team_stats.EXPRESSIONS`; Python evaluates
  it for shown columns and `derived_sql.py` turns the same expression into SQL
  for ranking. A test checks the two agree for every expression. A team season
  with a missing input or a zero divisor has no value and is not ranked.
- **Limits:** derived stats whose inputs are not stored per team season (points
  per game, scoring margin, which come from game results) cannot be ranked yet.
  Derived player stats (such as `player.games_played`) show as `None`.
