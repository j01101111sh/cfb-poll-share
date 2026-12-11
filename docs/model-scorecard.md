# Model scorecard (E10-01)

The scorecard is the model page, `/models/<slug>/`. A locked model shows it;
an unlocked model has nothing graded, so it shows the preview instead.

- **Tiles:** straight-up %, close-game SU %, and the record when the model
  disagreed with Vegas. Each sits beside its baseline scored on the *matched
  subset* (only games the baseline called), with the difference in points.
  SU is compared with Vegas, AP and CFP; close games with Vegas.
- **Calibration:** Brier, log loss and margin error, averaged over graded games.
  Shown as a dash when no graded game has the value.
- **Upcoming picks:** the E8-08 partial, under the summary.
- **Season filter:** `?season=YYYY`; anything else means all seasons.
- **Audit log and "All picks locked before kickoff"** stay on the page below the recipe.
- **Visibility:** same as the rest of the model page (`require_model_view`).

Counts come from `ModelSeasonSummary` (E9-05). One aggregate over `GradeResult`
supplies the calibration averages and the close-game Vegas subset, so the page
cost does not grow with games graded. Budget and query-count checks are in
`core/tests/test_performance.py`.

## Against the spread, calibration and best/worst calls (#490)

Three sections sit under the accuracy chart. They read `GradeResult` joined to
its `Pick` (the line, margin and win probability copied at lock time), so
nothing from after kickoff is used. No migration, no CFBD calls.

- **Against the spread (ATS):** the edge is `predicted_margin + spread`. Positive
  means the model likes the home side against the line. The model's side covers
  when it beats the line; a game that lands exactly on the line is a push.
  Records are shown for all picks with a line, and for edges of 3+ and 7+
  points. Pushes are listed apart and left out of the win rate. Picks without a
  spread or margin, and games where the model matches the line exactly (no side),
  are left out, as the close-game metric leaves out picks without a spread.
- **Calibration chart:** ten buckets of the model's home win probability. Each
  bucket plots its average prediction against the share of games home won. The
  label carries the game count. The same numbers are in a table. Drawn by
  `frontend/src/chart.ts` like the accuracy chart.
- **Best upset calls:** correct picks against the Vegas favorite, biggest
  underdog (by lock-time spread) first. **Biggest misses:** wrong picks, most
  confident first (distance of the home win probability from 50%). Five each.
- **Season filter:** follows the scorecard's `?season=`.

The pure functions (`ats_record`, `calibration_buckets`) are in
`predictions/services/metrics.py`; the queries are in
`predictions/services/spread_calibration.py`.
