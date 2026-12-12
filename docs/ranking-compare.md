# Compare two rankings

`/rankings/compare/` sets two rankings side by side: yours against a friend's,
or one ranking at two different weeks. There is no migration, nothing is stored
and nothing calls CFBD.

## Parameters

| Parameter | Meaning |
| --- | --- |
| `a`, `b` | Permalink slugs (the part after `/r/`). They may be the same ranking. |
| `week_a`, `week_b` | A poll week such as `regular-5`. Default: the latest. |
| `team` | A team season id for the trajectory chart. Default: the biggest gap. |
| `trajectory` | `1` builds the chart. Without it the page shows only the team picker and a button. |

Each ranking's detail page links here with `a` filled in. Both rankings must be
for the same season, and you must be allowed to open both (the rules in
`docs/ranking-access.md`); otherwise the page answers 403, or says the seasons
differ. A hand-ordered ranking has one week of its own and ignores the week
picker.

## What it shows

- **Agreement.** Spearman and Kendall (tau-a) correlation over the teams both
  rankings place, with that overlap size. Teams missing from one side are left
  out and re-ranking happens inside the overlap, so a missing team cannot shift
  the others. With fewer than two shared teams there is no correlation.
- **Biggest gaps.** The ten teams ranked on both sides whose places differ
  most. The gap is the first place minus the second, so ▲ means the second
  ranking likes the team more.
- **Rank by week.** A line chart (Chart.js, `frontend/src/chart.ts`) of one
  team's rank in both rankings at every poll week, with the same numbers in a
  table. Each week is worked out as of that week
  (`docs/ranking-as-of.md`), so there is no lookahead. This computes the ranking
  once per poll week and side, so it is slow on a long season and sits behind a
  "Show trajectory" button instead of loading with the page. Results are
  cached like any ranking result.

Code: `rankings/services/compare.py`, `rankings/views/compare.py`.
