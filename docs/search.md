# Team and player search

`/search/?q=` finds teams and players by name. The header carries the same
box on every page (E11-06).

## How it matches

`stats/services/search.py` normalises the query (trimmed, whitespace
collapsed, capped at 100 characters) and needs at least two letters. Teams
match on a school-name substring, an exact abbreviation, or PostgreSQL
trigram word similarity of 0.4 or more on the school; players match on a name
substring or the same similarity on the name. Hits are ordered by similarity,
then name, and limited to 8 per kind. Each player hit carries their newest
roster row (position, team, season).

Migration `stats/0010` creates the `pg_trgm` extension (a no-op if present;
it is a trusted extension, so the database owner may create it) and GIN
trigram indexes on `Team.school` and `Player.name`. `django.contrib.postgres`
is in `INSTALLED_APPS` for them.

Search never calls CFBD; it reads the warehouse only.

## Front end

- Without JavaScript the header form submits to `/search/` and gets a full page.
- With htmx the input sends `hx-get` 250 ms after typing stops. The view is an
  `HtmxTemplateView`, so a swap renders only the `results` partial (ADR 0004).
- `frontend/src/search.ts` makes the input a combobox: Arrow keys move the
  active option (`aria-activedescendant`), Enter follows its link, Escape
  or an outside click closes the dropdown.
- Below the `md` breakpoint the header shows a search icon linking to
  `/search/`, which has the same live box, so 360 px stays uncluttered.

## Profile links

Rows link to the `stats:team-profile` and `stats:player-profile` routes (kwarg
`pk`), the same names `stats/services/profile_links.py` uses. Until the profile
pages (E11) register them, rows fall back to the leaderboards: a team opens the
team leaderboard for its newest season, division and conference; a player opens
the player leaderboard for their newest season, conference and position. A hit
with no season or roster row on file is plain text.
