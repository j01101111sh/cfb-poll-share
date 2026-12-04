# Ranking ownership and visibility

All rules live in `rankings/services/access.py`. Views, search and exports call it; none re-implement a check.

| Actor | Open by link | Edit / delete | Hide / unhide |
|---|---|---|---|
| Owner | yes | yes | no |
| Other signed-in member | yes (not if hidden) | no | no |
| Staff | yes | no | yes |
| Anonymous or inactive | no | no | no |

- `instance_public` rankings are listed for signed-in members through `listed_rankings(user)`.
- `link_only` means unlisted: it opens by permalink but never appears in `listed_rankings`, search or exports. The owner's private page uses `owned_rankings(user)`, the only list that includes it.
- Staff hide sets `RankingConfig.hidden_by_staff`. A hidden ranking leaves every list and is closed to everyone but its owner and staff. Hiding does not change `config_hash`.
- A ranking whose owner deleted their account has no owner; nobody inherits edit rights.
- Anonymous visitors see nothing. The issue pointed at "open decisions" that PLAN.md does not contain, so this is the default; relax it in `can_view` and `listed_rankings` if Josh decides otherwise.
