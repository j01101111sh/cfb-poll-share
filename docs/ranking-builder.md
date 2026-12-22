# Ranking builder

<img src="images/ranking-builder-desktop.png" alt="Ranking builder, desktop" width="640"> <img src="images/ranking-builder-mobile.png" alt="Ranking builder, 360 px phone" width="180">

Members build a custom ranking at `/rankings/new/` and change one they own at
`/rankings/<slug>/edit/`. The page is a plain form, so it works without
JavaScript; the bundle and htmx add the steps, the slider, live percentages,
the picker search and the live preview.

## Steps

The page is one form shown as four steps (#842):

| Step | Holds |
| --- | --- |
| 1. Basics | Title, season, cohort, conference, normalization, missing values, visibility |
| 2. Stats | The share bar and the tabs "Your stats", "Add a stat" and, for a new ranking, "Templates" |
| 3. Games & timing | Prior year, recent games, which games count |
| 4. Review | A summary of the recipe, the backtest buttons and the full top 25 |

A bar at the bottom has Back, Save ranking and Next on every step, so a member
can save from anywhere. Steps 1 to 3 also show a one-line preview of the top
five.

The server marks the step to open with `data-active` (`builder_steps.py`): a
blank or existing ranking opens on Basics, a template and an add or remove on
Stats, and a refused save on the first step with a problem, which the step
links mark with "!". `builder-steps.ts` moves that mark. Every step stays in
the form, so all fields are submitted. When the browser refuses a field on a
hidden step, the script shows that step first. Without JavaScript all steps and
tab panels are shown one after another and the step links jump to them.

The form has `hx-validate="false"`: htmx would otherwise check the whole form
before each live preview and report fields on steps that are not shown. The
preview view validates for itself.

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

## Adding and removing in place

The add and remove buttons stay real submit buttons, so without JavaScript they
post the whole page as above. With JavaScript, htmx upgrades each of them
(`hx-post` to the same URL, which sends the clicked button's name and value with
the whole form) and the page is not reloaded:

- The view sees `HX-Request-Type: partial` and returns `builder_update.html`
  instead of the page: the stats section (the `stats_section` partial of
  `builder.html`) replaces `#stats-section`, and the preview, the preview
  strip, the Review summary and a status line are swapped out of band. The
  other steps are not touched, so nothing typed there is lost, and the scroll position stays. The section has
  `overflow-anchor: none`: without it Chrome's scroll anchoring lost the removed
  button it was anchored to and jumped to the bottom of the long stat picker.
- Focus: after an add the "Add a stat" tab stays up and takes focus, so more
  stats can be added; after a remove the section heading does (the server marks
  the element `data-autofocus`; `ranking-builder.ts` focuses it without
  scrolling). The search text typed in the picker is put back.
- Screen readers: `#builder-status` (`role="status"`) says what changed, for
  example "Added Rushing yards per game. 4 stats in the ranking."
- `hx-sync="#builder-form:replace"` cancels a preview still in flight, so a late
  preview of the old recipe cannot overwrite the new one.

Saving is still an ordinary post that redirects. The formula builder has no
add or remove step, so it is unchanged.

The game-points builder (`docs/game-points-rankings.md`) and the multi-step
builder (`docs/multi-step-rankings.md`) work the same way, through
`rankings/views/htmx_builder.py` (`render_builder` chooses the page or the
fragment). Their sections are `#rules-section` (`points_update.html`) and
`#stages-section` (`stages_update.html`), with `#points-preview` or
`#stages-preview` swapped out of band and the same `#builder-status` line.
Focus after a swap: the new rule's points field, the new stage's name field,
the new term's select, or the section heading after any remove. Their pickers
close after an add, since the new row is what the member edits next.
`initBuilderFocus` in `ranking-builder.ts` does the focusing for all three
builders.

## Live preview

The finished ranking is shown on its own page, with each team compared against the AP, Coaches and CFP polls:

<img src="images/ranking-results-desktop.png" alt="Ranking results, desktop" width="640"> <img src="images/ranking-results-mobile.png" alt="Ranking results, 360 px phone" width="180">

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
  `builder_preview.html` and `builder_update.html` (the htmx reply).
- `frontend/src/ranking-builder.ts`: slider/number sync, shares, picker search.
