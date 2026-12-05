# Rankings gallery and forking

<p><img src="images/ranking-gallery-desktop.png" alt="Rankings gallery, desktop" width="640"> <img src="images/ranking-gallery-mobile.png" alt="Rankings gallery, 360 px phone" width="180"></p>

- `/rankings/` (URL name `rankings:index`, which puts Rankings in the primary nav) lists `instance_public` rankings through `listed_rankings`, so link-only and staff-hidden rankings never appear. Sort with `?sort=newest` (default) or `?sort=forked`; ties fall back to newest. 20 per page. Sorting and paging are plain links; htmx swaps just `#gallery`.
- `/rankings/<slug>/` shows a ranking's recipe, owner and fork credit. Access follows `rankings/services/access.py` (403 when not allowed). Scoring results arrive with a later E7 issue.
- `POST /rankings/<slug>/fork/` calls `rankings.services.forking.fork_ranking`: copies the options and components into a new ranking owned by the member, `link_only`, `forked_from` set. `config_hash` matches the source until the copy is edited. Whoever may open a ranking may fork it, including link-only ones.
- A ranking whose owner deleted their account shows "Former member". If the source of a fork is deleted, `forked_from` becomes null and the credit disappears.
- Anonymous visitors are redirected to sign in.
- No migration. Fork count is a `Count("forks")` annotation and includes forks that are link-only.
