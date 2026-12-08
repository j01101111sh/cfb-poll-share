# Predictive leaderboard (E10-04)

`/predictions/` ranks public models by owner. It reads `ModelSeasonSummary`
(see `docs/grade-results.md`), so it never touches `GradeResult` and follows
re-grades through the summary refresh. There is no migration.

- **One row per owner**: their best qualifying model. Expanding the row lists
  their other versions. Models whose owner was deleted each get their own row.
- **Order** (`?sort=`, default `su`): two orderings, chosen from "Order by".
  - `su`, **SU accuracy**: SU accuracy, then close-game SU accuracy (no close
    games sorts last), then graded games. Models pick different games, so this
    can reward a model that faced an easier slate.
  - `vs_vegas`, **SU versus Vegas**: the model's SU minus the Vegas favorite's
    SU on the same games. Only the matched subset counts (games where the model
    picked and the consensus line at lock time had a favorite; pick'ems and
    missing lines drop out), using `vegas_games`, `vegas_model_correct` and
    `vegas_baseline_correct` from the season summaries (E9-04, E9-05). Ties fall
    to more matched games, then SU accuracy. A model with no matched games sorts
    below every model that has some.
  - The owner's headline model and "other versions" order follow the chosen
    sort. Every row shows its matched n ("+0.100 vs Vegas (20 matched)"), so a
    thin sample is visible. The gap is a difference in rates, so +0.100 is ten
    percentage points. The user guide (E13-03) has not landed yet; this section
    and the explainer on the page itself are where both orderings are described
    until it does.
- **Threshold**: `PREDICTIVE_LEADERBOARD_MIN_GRADED` (E3-05), 10 for the
  `friends` profile and 25 for `public`. An owner with no model at or above it
  appears under **Provisional**, by their best model. An owner with a
  qualifying model never also appears there.
- **Visibility**: only `instance_public` models. `link_only` models never show.
- **Season selector**: `?season=<year>` or all seasons (blank). With no value the
  newest season with data shows; a stale value falls back to that.
- **Access**: signed-in members only. Page requests make no CFBD calls.
