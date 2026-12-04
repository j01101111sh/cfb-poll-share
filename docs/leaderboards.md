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

## Team leaderboard page (E6-03)

`/leaderboards/` (`stats:leaderboards`, the name the primary nav looks for)
shows ranked team stats. `stats/services/team_leaderboard_page.py` turns the
query string into the page; the view is thin.

- **Tabs:** offense, defense, special teams and efficiency, defined in
  `stats/services/leaderboard_tabs.py`. Each lists stat keys; the first four
  are headline stats. Rank, team and the sort stat plus two headline stats are
  columns of every row; the rest, conference and percentile are in the row
  drawer. Every tab stat can be chosen with "Rank by".
- **URL state:** `category`, `stat`, `dir` (`asc` or `desc`), `season`,
  `conference`, `division` (`fbs`, `fcs`, `all`; default `fbs`) and `page`.
  Bad values fall back to defaults instead of erroring, and a page past the end
  shows the last page. Switching tabs keeps season, conference and division.
- **Partial updates:** `#leaderboard` is the swapped region (ADR 0004). Sort
  links, tabs, pagination and the GET filter form are plain HTML, so they work
  without JavaScript; htmx boosts them and pushes the URL.
- **Not yet:** qualifiers (minimum samples, E6-02) are not applied, and rate
  stats rank the whole cohort. Stats that are not rankable (points per game,
  scoring margin) are not offered.
