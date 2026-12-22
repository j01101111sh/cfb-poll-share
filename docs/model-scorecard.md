# Model scorecard

The scorecard is the first tab of the model page, `/models/<slug>/`. A locked
model shows it; an unlocked model has nothing graded, so it shows the preview
instead.

<img src="images/model-page-desktop.png" alt="Model page, desktop" width="640"> <img src="images/model-page-mobile.png" alt="Model page, 360 px phone" width="180">

## Page layout (#855)

The header shows the name, version, owner, lock state and visibility, with
**Pin model**. The owner of a locked model also gets **Fork as v<n>**, which
opens the fork form on the Versions tab. Nothing is forked until that form is
sent.

The rest of the page is split into tabs, chosen with `?tab=`, the same way as the
[ranking detail page](ranking-detail.md). They are server-rendered links, so they
work without JavaScript. The season filter is kept when switching tabs, and an
unknown tab means Overview.

| Tab | What it holds |
| --- | --- |
| Overview (default) | For a locked model, the season filter, the headline tiles (straight-up %, close-game %, Brier), the full scorecard, the share image, the accuracy chart and the spread calibration. Then the status summary. For an unlocked model, the status summary and the preview, labelled **Not locked**. |
| Picks | Upcoming picks and lock times (the preview for an unlocked model), with links to the game log, the upcoming picks page and the rest-of-season projection. |
| Recipe | Frozen formula, stats, stages, rules and the source ranking. |
| Versions | Version list, compare links and, for the owner of a locked model, the fork form. |
| Activity | Audit log, comments (when `model_comments` is on) and, for the owner, the simulation form (when `simulation` is on). |

The tab list and parsing live in `predictions/services/model_tabs.py`. The
headline tiles repeat numbers from the scorecard
(`predictions/services/summary_tiles.py`); they compare with Vegas and show
nothing new.

## What the scorecard shows

- **Tiles:** straight-up %, close-game SU %, and the record when the model
  disagreed with Vegas. Each sits beside its baseline scored on the *matched
  subset* (only games the baseline called), with the difference in points.
  SU is compared with Vegas, AP and CFP; close games with Vegas.
- **Calibration:** Brier, log loss and margin error, averaged over graded games.
  Shown as a dash when no graded game has the value.
- **Upcoming picks:** the E8-08 partial, on the Picks tab.
- **Season filter:** `?season=YYYY`; anything else means all seasons.
- **Audit log and "All picks locked before kickoff"** are on the Activity tab.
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
