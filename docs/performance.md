# Performance and query-count checks

E13-06. Run before each release. Everything here runs in the normal test
suite, so CI also guards it.

```
uv run pytest core/tests/test_performance.py \
  stats/tests/test_leaderboard_cache.py rankings/tests/test_compute.py --no-cov
```

## No N+1 queries

`core/tests/test_performance.py` requests each list page, adds more rows of
whatever it lists, and requests it again. The query count must be identical
(a page that queries per row would grow) and under a ceiling. The helper is
`core/tests/support/query_budget.py`.

| Page | Ceiling | Where the rows grow |
| --- | --- | --- |
| `/leaderboards/` | 12 | teams |
| `/leaderboards/players/` | 14 | players |
| `/search/` | 10 | matching teams and players |
| `/rankings/` | 14 | public rankings |
| `/models/<slug>/games/` | 16 | graded games |
| `/models/<slug>/` | 20 | picks |

Team and player profiles have their own query assertions in
`stats/tests/test_team_profile_page.py` and `test_player_profile_page.py`.
Add a row to the test and to this table when a new list page ships.

## Lock sweep reads

A sweep reads each poll, rating release, game's lines and recipe's box scores
once, however many games and models it locks
(`predictions/services/lock_inputs.py`, guarded by
`predictions/tests/test_lock_inputs.py`). A new input to a pick should be read
through `LockInputs` if games share it, keyed by the moment it was read for.

## Compare page trajectory

The trajectory reads the recipe, week cutoffs and data version once
(`rankings/services/weekly_ranks.py`), so with scores cached its queries do not
grow with the number of poll weeks. An uncached week still reads the box scores
before its own cutoff. Guarded by `rankings/tests/test_weekly_ranks.py`.

## Time budgets

| Budget | Test | Result (2026-12-08, CI-class sandbox) |
| --- | --- | --- |
| Uncached FBS leaderboard (134 teams, 110 stats), under 1 s (E6-07) | `test_full_fbs_table_renders_within_the_budget` | 123 ms |
| Cold FBS ranking computation, under 1 s (E7-10) | `test_cold_fbs_computation_under_one_second` | 18 ms |
| Graded game log, season of games, under 1 s | `test_game_log_page_is_fast_with_a_season_of_games` | 25 ms |

The model scorecard (E10-01) is the model page, `/models/<slug>/`. It reads the
season summaries plus one aggregate over `GradeResult`, so its cost does not
grow with the games graded. Its budget test is
`test_scorecard_page_is_fast_with_a_season_of_games` (1 s), and
`test_model_page_has_no_n_plus_one` covers its queries.
