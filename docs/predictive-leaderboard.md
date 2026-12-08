# Predictive leaderboard (E10-04)

`/predictions/` ranks public models by owner. It reads `ModelSeasonSummary`
(see `docs/grade-results.md`), so it never touches `GradeResult` and follows
re-grades through the summary refresh. There is no migration.

- **One row per owner**: their best qualifying model. Expanding the row lists
  their other versions. Models whose owner was deleted each get their own row.
- **Order**: SU accuracy, then close-game SU accuracy (no close games sorts
  last), then graded games.
- **Threshold**: `PREDICTIVE_LEADERBOARD_MIN_GRADED` (E3-05), 10 for the
  `friends` profile and 25 for `public`. An owner with no model at or above it
  appears under **Provisional**, by their best model. An owner with a
  qualifying model never also appears there.
- **Visibility**: only `instance_public` models. `link_only` models never show.
- **Season selector**: `?season=<year>` or all seasons (blank). With no value the
  newest season with data shows; a stale value falls back to that.
- **Access**: signed-in members only. Page requests make no CFBD calls.
