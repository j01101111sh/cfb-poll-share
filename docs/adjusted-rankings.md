# Human-assisted rankings

A member can start from any ranking they may open (a formula ranking or a
hand-ordered one) and adjust it by hand, so the result is part computer and part
human. Press **Adjust by hand** on a ranking's page. That makes your own copy
(`link_only`) of the ranking's top 25 for the week you were looking at, and opens
the editor at `/rankings/<slug>/adjust/`. The base ranking is never changed.

## What you can do

- **Move** a team up or down (buttons or the drag handle, same control as
  [hand-ordered rankings](manual-rankings.md); 44×44 px targets, works at 360 px).
- **Pin** a team to its place. Other teams jump over a pinned team, and a pinned
  team has no move buttons. Unpin it to move it.
- **Add a note** of up to 280 characters per team.
- **Limit moves**: an optional number of places a team may move from its computed
  rank. The server rejects a save that goes beyond it.

Teams cannot be added or removed: the set is the computed top teams.

## What is stored

An adjusted ranking is a hand-ordered ranking (`mode = manual`) with extras, so
the results page, poll comparison, gallery, exports and forks work without
special cases.

| Where | What |
| --- | --- |
| `RankingConfig.adjusted_from` | The base ranking (kept as null if the base is deleted). |
| `RankingConfig.max_move` | The optional move limit. |
| `ManualRankingEntry.computed_rank` | The base ranking's place when the copy was made. Never editable, so the computed order stays on record. |
| `ManualRankingEntry.position` | The final place. |
| `ManualRankingEntry.pinned` | Whether the team holds its place. |

The results table adds **Computed** (with "pinned" where it applies) and
**Moved** (▲2, ▼1, = or —, with spoken text) columns next to the usual poll
columns. Moved is computed rank minus final rank. `migrations/rankings/0004_adjusted_rankings`.

## Decisions

| Question | Choice |
| --- | --- |
| Who may adjust or classify | The owner only (`require_edit`). Staff and other members get 403 on the editor. |
| Copying | Anyone who can view the base may copy it (`require_view`). |
| Predictive | **Not allowed**, like hand-ordered rankings. A hand-adjusted order cannot be shown to ignore results that came after it was written, so the no-lookahead rule cannot be met. The detail page says so and `make_predictive` raises a `ValidationError`. |
| Week | The week the copy was made for; fixed afterwards. |
| Forking | A fork keeps `adjusted_from`, computed ranks, pins and the move limit. |
| `config_hash` | Same rule as hand-ordered rankings: mode, week and team order. Pins, notes and the limit do not change it. |

## Quota

No CFBD calls: the copy reads the base ranking's stored results and polls.
