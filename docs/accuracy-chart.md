# Cumulative accuracy chart

The model page (`/models/<slug>/`) draws a line chart under the scorecard tiles on its Overview tab:
running straight-up (SU) accuracy after each week, for the model, the Vegas
favorite and the AP poll favorite.

- **Source:** `ModelWeekSummary` rows (E9-05), summed week by week in
  `predictions/services/accuracy_trend.py`. No extra query on `GradeResult`.
- **Matched subsets:** the model line covers every graded game. Each baseline
  line covers only the games that baseline called. The table adds "Model on
  Vegas games" and "Model on AP games" (in the row drawer at 360 px) so the
  gap can be read like for like.
- **Gaps:** a baseline with no calls yet has no point (shown as a dash in the table).
- **Season filter:** follows the scorecard's `?season=`. All seasons labels each
  point with its year; postseason weeks read `Post n`.
- **Accessibility and CSP:** drawn by `frontend/src/chart.ts` (ADR 0004) from a
  `json_script` block, so no inline script. The same numbers are in the table
  under it, and the legend sits under the chart. Nothing needs hover.
