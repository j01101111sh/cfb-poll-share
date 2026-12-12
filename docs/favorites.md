# Favorites and the personalized home page

Signed-in members can pin teams, conferences and predictive models. The home page then turns into a small dashboard. Pins are private: nobody else sees them, and anonymous visitors get the normal home page.

## Pinning

- A team page has **Pin team** and, when the team has a conference that season, **Pin \<conference\>**.
- A model page has **Pin model**.
- The button posts to `/favorites/` (`core:favorite-set`) and returns to the page. It works without JavaScript.
- Each member can pin at most 25 of each kind. Pinning and unpinning are both safe to repeat.

Pins live in `core.Favorite`: one row per pin, with exactly one of `team`, `conference` or `model` set (enforced by a check constraint). Deleting a member, team, conference or model deletes its pins.

## What the home page shows

All of it comes from the local database, with fixed limits, so the page costs the same however much data exists (`core/services/home_favorites.py`).

- **Pins**: links to everything pinned.
- **Upcoming games**: the next 8 unfinished games of pinned teams or teams in pinned conferences. Under each game, the *locked* picks of the models you pinned or own. Nothing is recomputed, so a game that has not locked shows no picks.
- **Your models, latest week**: your 5 newest live models and each one's latest graded week.
- **New from the group**: the 5 newest models other members shared with the whole instance.

No CFBD calls are made.
