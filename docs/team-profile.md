# Team profile page (E11-02)

`/teams/<pk>/` (`stats:team-profile`, `pk` is the `Team` primary key) shows one
team's season. It is public, reads only the warehouse and never calls CFBD.

| Query param | Meaning |
| --- | --- |
| `season` | Season year; the team's latest season when missing or unknown |
| `stat` | Stat for the weekly trend and the game log's last column; the first stat in `TREND_STAT_KEYS` when missing or unknown |

## Sections

- **Header:** locally served logo (`stats:team-logo`), conference, record,
  conference record and the latest rank in each poll that ranks the team.
- **Percentile bars:** each stat in `PERCENTILE_STAT_KEYS` against the FBS
  cohort (`profile_percentile`). A longer bar is always better, because the
  percentile is already adjusted for `higher_is_better`. The bars are
  `<meter>` elements, so there is no inline style. Under each bar are the FBS
  median and the team's conference median for that season (`team_cohort_median`,
  same cohorts as the percentile, derived stats through the same SQL
  expressions). A dash means the cohort does not apply (an FCS team has no FBS
  median, an independent no conference median). The cohort is not trimmed to a
  minimum sample.
- **Weekly trend:** Chart.js line chart of the chosen stat, in each game and
  season to date, with the same numbers in a table. The `#trend` region is
  swapped by htmx when the stat changes and works without JavaScript.
- **Game log, splits:** `load_team_log` and `team_splits` (venue, conference,
  result).
- **Players:** the season's roster (first 150). Names link to the player profile
  (`stats:player-profile`, see `docs/player-profile.md`).
- **Compare link:** opens `stats:matchup` with `?team=<pk>` filled in (see
  `docs/matchup.md`).

The stat lists live at the top of `stats/services/team_profile_page.py`. A stat
that is not defined is left out. Games are counted as of now, so a result
appears only after kickoff.

## Charts (ADR 0004)

`frontend/src/chart.ts` is its own Vite entry (about 60 KB gzipped, budget
65 KB, checked by the build). A page loads it with
`{% frontend_entry "frontend/src/chart.ts" %}` and supplies
`<canvas data-chart="<id>">` plus a `json_script` block with that id holding
`{"labels": [...], "series": [{"label": "...", "data": [...]}]}`. Colours come
from the design tokens and animation is off for `prefers-reduced-motion`.

## Cost

About 30 queries for 12 percentile bars plus 3 each for the log, splits and
trend. Percentiles are the bulk; cache them if a profile is ever slow.

## Opponent filter (#552)

`?opponents=p4` limits the page's game-based numbers (record, game log, splits and trend) to games against Power 4 opponents; `?opponents=conference` limits them to opponents in the team's own conference that season. The default is every opponent. The choice survives season and trend-stat changes.

- **Power 4** means the ACC, Big Ten, Big 12 and SEC (CFBD conference ids), the Pac-12 through 2023, and Notre Dame as a named exception. Membership is read from the opponent's `TeamSeason` in the game's season, never a current team list. The sets live in `stats/services/opponent_filter.py`.
- FBS Independents are not a league, so an independent team has no conference opponents and sees an empty state with a link back to all opponents.
- Percentile bars and their medians always use every game. Season-only stats (PPA, success rate) have no per-game rows and cannot be filtered.
- No extra queries per game; the opponents' conferences come from the games query's joins. No migration.
