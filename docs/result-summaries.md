# Season and weekly result summaries (E9-05)

`ModelWeekSummary` (model, season, season type, week) and `ModelSeasonSummary`
(model, season) hold plain counts built from `GradeResult`, so scorecards and
leaderboards read one row instead of scanning every game.

- Counts: `graded`, `su_correct`, `close_graded`/`close_su_correct` (spread of 7
  or less), `excluded`, and `vegas_disagree_games`/`vegas_disagree_model_won`.
- Baselines (`vegas_`, `ap_`, `cfp_`): `*_games` is the matched subset (games
  where the baseline made a call), with `*_model_correct` and
  `*_baseline_correct` counted on that same subset.
- A week row covers that week alone; a season row is the sum of its weeks. The
  running total through a week is `result_summaries.cumulative_through`
  (regular season before postseason). Rates are computed on read.

**Incremental.** `grade_game` calls `refresh_game`, which recomputes the game's
week from `GradeResult` (replace, never add, so a score correction cannot double
count) and re-sums the season. **Rebuild:** `manage.py rebuild_result_summaries
[--season N] [--model ID]`. Both use the same query, and a test checks they agree.

Voiding a graded pick (`mark_result_voided`, #174) also calls `refresh_game`.
Anything else that changes `GradeResult` rows should do the same, or run the
rebuild.
