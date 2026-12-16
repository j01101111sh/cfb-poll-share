# Comparing two models or versions

`/models/compare/?a=<slug>&b=<slug>` (#600) puts two predictive models side by
side. Each version's page links to it from the Versions list. Any signed-in
member may open it for any two models they can open. It reads stored grades
and recipe snapshots only: no CFBD calls, nothing is recomputed.

## What it shows

- **Scorecards side by side:** games graded, straight-up rate, the Vegas, AP
  and CFP matched comparisons and the calibration metrics, each model over every
  game *it* graded. The two sets of games differ, so this is not like for like.
- **On the games both graded:** the matched subset. Only games where neither
  pick was excluded count. It reports straight-up, Brier score, margin error,
  who won the games where they disagreed, and (where both copied the same Vegas
  outcome at their own lock times) how each did on games Vegas called. This
  follows [baseline-grading.md](baseline-grading.md).
- **What changed in the recipe:** stats added, removed or re-weighted (matched
  by stat key), then every other option or margin parameter that differs
  (cohort, normalization, missing policy, game filter, home-field advantage,
  `k`, `sigma` and so on), from the frozen recipe each model locked with.

`?season=<year>` limits both scorecards and the matched subset to one season.

Not covered: against-the-spread results (grades do not store a spread result)
and a comparison of picks game by game.
