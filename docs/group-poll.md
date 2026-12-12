# Group Poll

A weekly poll built from members' official ballots, in the style of the AP poll.
It lives at `/group-poll/`; "Group Poll" is also a button on the rankings gallery.

## Ballots

Each member picks one of **their own** rankings as their ballot for a season at
`/group-poll/ballot/`. Any kind of ranking works (weighted, formula, game points,
multi-step, hand-ordered, consensus or human-adjusted). Only the owner decides:
staff and other members cannot set or change someone's ballot, and a ranking
hidden by staff does not vote. Choosing "No ballot" withdraws.

Designating a ballot means its title and your name are listed on each poll. The
ranking itself stays as private as you set it; only its top 25 for the week is
copied into the poll.

## How a poll is built

A recurring job (hourly, no CFBD calls) builds the Group Poll for the **newest**
stored poll week of every season that has ballots, once. Earlier weeks are not
filled in afterwards, so joining mid-season does not rewrite history.

- Each ballot is the ranking's top 25 for that week. A ranking that is not
  hand-ordered is read as of the week, the same as its own results page, so games
  after the week do not count (except for the newest week, which is
  season-to-date, as on the ranking's page). A hand-ordered ranking is for one
  week, so it votes only in that week's poll.
- First place is worth 25 points down to 1 for 25th. A team's points are the sum
  over ballots.
- Ties break by first-place votes, then the number of ballots listing the team,
  then its best single rank, then its name.
- Movement is the change in place since the previous Group Poll of the season:
  `+4`, `-2`, `=`, or `NEW` for a team that was not in the previous top 25.
- Teams past 25th that got votes appear under "Also receiving votes" with their
  points. The table's drawer shows first-place votes, ballots listing the team and
  the high-low spread of ballot ranks.

## Snapshots

A release is never rebuilt. The ballots, picks and results are copies, so editing
or deleting a ranking, switching your ballot or deleting your account later does
not change a past poll. A deleted account's name stays on the ballots it cast.

## Reddit and Discord posts

`/group-poll/post/` shows the poll as a Reddit Markdown table or a fixed-width
Discord block (Discord draws no tables), with a copy button and a `.md` download.
Downloads count toward the export rate limit. Team names are escaped so they
cannot break the table or ping anyone.

## Data

`rankings/0012_group_poll` adds `Ballot`, `GroupPollRelease`, `GroupPollBallot`,
`GroupPollPick` and `GroupPollEntry`. Nothing calls CFBD.
