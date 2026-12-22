# Rankings gallery and forking

<img src="images/ranking-gallery-desktop.png" alt="Rankings page, desktop" width="640"> <img src="images/ranking-gallery-mobile.png" alt="Rankings page, 360 px phone" width="180">

- **New ranking** (top right) opens a menu of ranking types: Weighted (the default), Game points, Formula, Multi-step, Hand-ordered and Consensus, then Import a recipe. A type switched off in the feature settings is left out. The menu is a `<details>` element, so it works without JavaScript; with it, Escape and a click outside close the menu and the arrow keys move between items. The menu and the "Start from a type" grid read one list, `rankings/services/ranking_types.py`.
- `/rankings/` (URL name `rankings:index`, which puts Rankings in the primary nav) has three tabs, chosen with `?tab=`:
  - `explore` (default): one spotlighted ranking with its current top five teams, the five newest rankings from members, and a "Start from a type" grid that links to each builder (types switched off in the feature settings drop out). The spotlight is the ranking with the most forks in the last 30 days; with none it falls back to the most forked ever, then the newest, and its heading says which. The top five come from `build_results`, so they are cached and never call CFBD; a ranking that cannot be scored just shows no preview.
  - `all`: every `instance_public` ranking through `listed_rankings`, so link-only and staff-hidden rankings never appear. Sort with `?sort=newest` (default) or `?sort=forked`; ties fall back to newest. 20 per page. Sorting and paging are plain links; htmx swaps just `#gallery`.
  - `mine`: the viewer's own rankings through `owned_rankings`, including link-only ones, newest first. Only the owner sees this list.
  There is no favorites tab: favorites cover teams, conferences and models, not rankings.
- `/rankings/<slug>/` shows a ranking's recipe, owner and fork credit. Access follows `rankings/services/access.py` (403 when not allowed). Scoring results arrive with a later E7 issue.
- `POST /rankings/<slug>/fork/` calls `rankings.services.forking.fork_ranking`: copies the options and components into a new ranking owned by the member, `link_only`, `forked_from` set. `config_hash` matches the source until the copy is edited. Whoever may open a ranking may fork it, including link-only ones.
- A ranking whose owner deleted their account shows "Former member". If the source of a fork is deleted, `forked_from` becomes null and the credit disappears.
- Anonymous visitors are redirected to sign in.
- No migration. Fork count is a `Count("forks")` annotation and includes forks that are link-only.
