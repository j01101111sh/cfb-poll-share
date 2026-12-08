# Hand-ordered rankings

To start from a computed ranking and nudge it instead, see [human-assisted rankings](adjusted-rankings.md).

A member can order up to 25 teams by hand for one week, instead of building a
weighted formula. The result looks and shares like any other ranking: it has a
permalink, a gallery entry, forks, and the AP, Coaches and CFP delta columns.

Create one at `/rankings/new/manual/` ("New hand-ordered ranking" in the
gallery). The owner edits it at `/rankings/<slug>/order/`.

## The page

Options: title, season, cohort (and conference), part of the season and week,
and visibility. Then the order: each team has a position number, an optional
note (up to 280 characters), a drag handle, **up** and **down** buttons and
**Remove**. Teams are added from a list of the teams that played in the chosen
season and cohort.

- Without JavaScript the buttons post the form and the server moves, adds or
  removes the team, then draws the page again. Nothing is saved until **Save**.
- With JavaScript (`frontend/src/reorder-list.ts`) a click on up or down moves
  the row in the page and keeps focus on the button, a drag handle moves it
  with the pointer, and a polite live region says "Alpha moved to position 2 of
  5." Handles use `touch-none` so dragging does not scroll the page.
- Every target is at least 44×44 px and the layout is one column, so it works
  at 360 px.
- The order that is posted is the order of the `team` fields in the form. The
  server rewrites positions 1, 2, 3 ... on every save.

`reorder-list.ts` is generic. Any page can use it by following the markup
contract at the top of the file (`data-reorder-root`, `-list`, `-item`,
`-handle`, `-move`, `-position`, `-status`).

## Server-side checks

The server never trusts the browser: 1 to 25 teams, each team must play in the
ranking's season and cohort, a team listed twice keeps its first place, unknown
ids are dropped, notes are trimmed and limited to 280 characters, and the week
is required (1 to 20).

## Decisions

| Question | Choice |
| --- | --- |
| Who may edit | The owner only. Staff and other members get 403 (same rule as formula rankings, `rankings.services.access.require_edit`). |
| Visibility, permalink, gallery | Unchanged: the same `visibility` field, `/r/<slug>/` link, `listed_rankings`, and staff hiding. The gallery marks hand-ordered rankings. |
| Fewer than 25 teams | Only the teams the owner ranked are listed, with their own positions. A team the poll ranks but the owner left out is not shown, and a ranked team the poll left out shows `NR`. The page says how many teams there are. |
| Poll comparison | Deltas use the same code as formula rankings. The ranking is pinned to its week, so the week selector offers only that week. If no poll was released that week every delta is a dash. |
| As-of week | Not applicable: the order *is* the week's view. Any `?week=` other than the ranking's own is ignored. |
| Score column | Hand-ordered rankings have no score, so the table leaves the column out. Notes appear in the row drawer. |
| Predictive classification | **Not allowed.** There is no formula to snapshot or grade, and a hand-made order cannot be shown to ignore results that came after it was written, so the no-lookahead rule cannot be met. The detail page hides **Make predictive**, the page answers 404, and `make_predictive` raises a `ValidationError` with the reason. |
| Switching mode | **Blocked.** A ranking keeps the mode it was created in (`mode` is not an editable field). The formula builder redirects a manual ranking to its own page, and the order page answers 404 for a formula ranking. To change approach, make a new ranking. |
| Forking | A fork copies the mode, week, order and notes, starts `link_only`, and has the same `config_hash` until edited. |
| `config_hash` | For manual rankings it covers the mode, week and team order (not notes). Formula rankings keep exactly the hash they had before. |

## Data and quota

New tables and columns (migration `rankings/0003_manual_rankings`):
`RankingConfig.mode`, `week_season_type`, `week` and `ManualRankingEntry`
(`config`, `team`, `position`, `note`). No CFBD calls: the page reads stored
teams and polls only.
