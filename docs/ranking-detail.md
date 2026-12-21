# Ranking detail page

`/r/<slug>/` is split into tabs, chosen with `?tab=` (see
[ranking permalinks](ranking-permalinks.md)). The tabs are server-rendered
links, so they work without JavaScript and every tab has its own URL. The week
and poll in the query string are kept when switching tabs.

| Tab | What it holds |
| --- | --- |
| Results (default) | The poll and week filters, notes, the permalink, exports, the share image, the results table and stage-by-stage lists. The htmx results swap happens inside this tab. |
| Recipe | How the ranking is made: cohort, season, normalization, stats, stages, rules or consensus sources. |
| Models | Models built from this ranking that the viewer may see. Hidden when there are none. |
| Tools | Compare, stability and, when its feature is on, the backtest form. |

The header always shows the main action (Fork, or Edit for the owner) and a
**More** menu with Download recipe, Adjust by hand, Discuss in the forum, Make
predictive model and Back to the gallery. Feature toggles still hide the
actions they control.

The tab list and parsing live in `rankings/services/detail_tabs.py`.
