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
