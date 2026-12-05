# Ranking builder

<p><img src="images/ranking-builder-desktop.png" alt="Ranking builder, desktop" width="640"> <img src="images/ranking-builder-mobile.png" alt="Ranking builder, 360 px phone" width="180"></p>

Members build a custom ranking at `/rankings/new/` and change one they own at
`/rankings/<slug>/edit/`. The page is a plain form, so it works without
JavaScript; the bundle and htmx add the slider, live percentages, the picker
search and the live preview.

## How a recipe is posted

The form posts the options (title, season, cohort, conference, normalization,
missing values, visibility) and, for the stats, parallel lists `stat` (keys) and
`weight`. `rankings.services.builder.parse_rows` turns them into rows: only
active team stats are kept, a stat listed twice keeps its first row, and a
weight is checked to be from 0.0001 to 100 (rounded to four places).

Three buttons post to the same URL:

| Button | Effect |
| --- | --- |
| `add_stat=<key>` | Draw the form again with the stat added (weight 1). Nothing is saved. |
| `remove_stat=<key>` | Draw the form again without the stat. Nothing is saved. |
| Save (default) | Validate, save the config and replace its components, then open the ranking. |

A hidden Save button comes first in the form so that pressing Enter in a field
saves instead of removing a stat.

## Live preview

The finished ranking is shown on its own page, with each team compared against the AP, Coaches and CFP polls:

<p><img src="images/ranking-results-desktop.png" alt="Ranking results, desktop" width="640"> <img src="images/ranking-results-mobile.png" alt="Ranking results, 360 px phone" width="180"></p>

`hx-post` on the form sends it to `/rankings/preview/` 500 ms after typing stops
(and on `change`). The endpoint scores the unsaved recipe with
`compute.score_components` and returns the top 25 as an HTML fragment. It saves
nothing, is not cached (each recipe is new) and never calls CFBD; it costs one
query for the stat matrix. Stat warnings from E7-03 (same family, cancelling,
correlated, low coverage) are listed above the table.

Typing in the picker's search box is not a change to the recipe: the script
stops that event before htmx sees it.

## Permissions

Any signed-in member may open the new page and the preview. Only the owner may
open or post the edit page; staff and other members get 403, anonymous visitors
are sent to sign in (`rankings.services.access.require_edit`).

## Files

- `rankings/services/builder.py`: rows, picker groups, preview, save.
- `rankings/forms/ranking_builder.py`: the options form.
- `rankings/views/builder.py`, `builder_preview.py`; templates `builder.html`
  and `builder_preview.html`.
- `frontend/src/ranking-builder.ts`: slider/number sync, shares, picker search.
