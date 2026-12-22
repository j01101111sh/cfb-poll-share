# Conference strength

How strong is a conference? A league's own records say little, because its
teams mostly play each other. This feature measures a conference by how its
teams do **outside** it. It uses only games already in the warehouse, so it
costs no CFBD calls, and page requests never call CFBD.

Code: `stats/services/conference_strength.py` (the measure),
`stats/services/conference_page.py` (the table), `stats/views/conferences.py`,
`stats/services/conference_detail.py` and `stats/views/conference_detail.py`
(one conference).
No migration.

## The measure

**Conference strength** = the conference's win percentage in non-conference
games **against FBS opponents**. A tie counts half a win. It is a fraction
from 0 to 1, and is empty until the conference has played such a game.

- A game is non-conference when its two teams were not in the same conference
  that season. Membership comes from each game's own `TeamSeason`, so
  realignment never rewrites an earlier season.
- **FCS and lower-division opponents** are not part of the strength. Their
  games are shown separately ("vs FCS and lower") so a conference that
  scheduled many of them is visible and gets no credit for the wins.
- **Independents** (CFBD's "FBS Independents") are one group, but they are not
  a league: games between two independents are non-conference.
- A team with no conference has no strength. Its opponents still earn the
  result.
- Games count as in `game_totals.counted_games`: completed, scored, not
  cancelled, already kicked off.

I started with game results only, as the issue allows. A rating-based measure
(the average SP+ of a conference's teams) can be added later from
[computer ratings](ratings-sync.md); ratings are latest-value snapshots, so it
would not be available as of a past week.

## The page

`/conferences/` (`stats:conferences`) lists every FBS conference for a season:
rank, strength, non-conference record against FBS, average margin and team
count. "vs FCS and lower", the top team and the bottom team (by overall record)
are in each row's drawer. Strength, margin and team count sort from the
heading links. Season and sort are in the query string (`season`, `sort`,
`dir`). It works at 360 px with the shared mobile table.

## One conference

`/conferences/<pk>/` (`stats:conference-page`), where `pk` is the
`Conference` primary key, is reached from the conference names on
`/conferences/`. It shows the conference's strength, rank, non-conference
record against FBS and average margin, taken from the same
`conference_strengths(season)` call as the table, then a table of its FBS teams
with their overall record and average margin. Teams link to their profiles.

`season` picks a season; a missing or unknown one shows the newest season in
which the conference has FBS teams. Membership comes from `TeamSeason`, so a
team that changed conference appears only in the seasons it was there. The
independents are a grouping, not a league, so they have no page.

## As a ranking stat

`team.conference_strength` is a team's conference's strength. It is on the
leaderboards (Record tab, "more") and can be a ranking component. It is not
stored: it is worked out per season and handed to the database as constants,
like strength of record, so it can be sorted and ranked. Every team in a
conference shares its value, including the team's own results.

## As of a week

`team_conference_strength(season, before=cutoff)` reads only games that
kicked off strictly before the cutoff, and drops games with no kickoff time.
Unlike other game-result stats, conference strength is therefore available in
as-of-week rankings (`docs/ranking-as-of.md`). Tests:
`stats/tests/test_conference_strength.py::test_no_lookahead_before_cutoff` and
`rankings/tests/test_as_of_conference_strength.py`.
