# Ranking permalinks

A ranking's canonical URL is `/r/<slug>/`. The slug is random, never changes
and is not derived from the title, so renaming a ranking keeps every link
working. Opening a ranking still follows `rankings.services.access`: sign-in is
required, and a hidden ranking answers 403 to everyone but its owner and staff.

The old path `/rankings/<slug>/` answers a permanent redirect to `/r/<slug>/`
and keeps the query string, so links shared earlier still work. `/rankings/`
(the gallery), `/rankings/new/`, `/rankings/<slug>/edit/` and
`/rankings/<slug>/fork/` are unchanged.

## Reproducing a view

| Parameter | Values | Effect |
| --- | --- | --- |
| `poll` | `ap`, `coaches`, `cfp` | Limit the table to that poll and offer only the weeks it was released. Omitted means all polls. |
| `week` | `10`, or `postseason-1` | The poll release week to compare with. A bare number is a regular-season week. The older `regular-10` form is accepted. |
| `tab` | `results`, `recipe`, `models`, `tools` | The page's tab. Omitted or unknown means results; `models` only exists when the viewer can see a model built from the ranking. |

Unknown values fall back to all polls and the latest week. A week that the
chosen poll did not release also falls back to its latest week.

## Copy link

The results section shows the full URL in a read-only box with a Copy link
button (shown once the script runs). The URL is built from `APP_BASE_URL` and
carries the poll and week currently selected, so what the sender saw is what the
recipient gets. It is rebuilt each time the selectors change. The code is in
`rankings/services/permalinks.py`.
