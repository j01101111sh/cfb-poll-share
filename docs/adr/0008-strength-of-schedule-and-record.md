# 0008. Strength of schedule and strength of record

- Status: Proposed
- Date: 2026-12-07
- Issue: #366 (E14-06)
- Deciders: `j01101111sh`

## Context

#366 adds raw wins and losses, strength of schedule (SOS) and strength of
record (SOR). Wins, losses and win percentage are settled by counting games.
SOS and SOR need a definition, and SOR needs a rating of every opponent.

Constraints:

- Derived stats are SQL expressions where feasible, not stored (project
  decision), so leaderboards can sort and rank by them.
- CFBD quota is 1,000 calls a month (`quota-impact`). Page requests never call
  CFBD.
- Model integrity: season stats and ratings are latest-value snapshots
  ([ADR 0005](0005-data-model-and-stat-storage.md)), so nothing built on them
  may feed a pick.

## Options considered

### SOS

- **A. Opponents' win percentage (OWP).** Mean win percentage of the team's
  opponents, each taken without its game against the team. Pure SQL, no
  ratings, uses only completed games.
- **B. Mean opponent SP+ rating.** Needs the ratings sync and is not a record.
- **C. NCAA formula `(2 OWP + OOWP) / 3`.** Needs opponents' opponents, which
  makes the SQL much heavier, for a small change in order.

### SOR rating input

- **A. SRS from game margins.** No new calls, but iterative, and not a
  published rating people can check.
- **B. CFBD SP+ rating** (`/ratings/sp`, one call a season). A published,
  well known rating. Chosen by `j01101111sh` on 2026-12-07.
- **C. Opponent win percentage.** Pure SQL but a weak strength measure.

## Decision

**Records.** A counted game is completed, not cancelled, has both scores and
has kicked off. A win has more points. A tie is neither a win nor a loss and is
worth half a win in win percentage. Postseason games and games against
lower-division opponents count as any other game (only FBS and FCS games are
stored). Wins, losses and win percentage are SQL expressions over those games.

**SOS: option A.** Mean win percentage of the team's opponents, each opponent's
record taken from its *other* games, so a team's own result never feeds its
schedule. An opponent with no other counted game adds nothing. Higher means a
harder schedule, and ranks first. It is a SQL expression (nested correlated
subqueries) and agrees with the Python path under test.

**SOR: option B.** SOR is the probability that a reference team would win at
least as many games as the team did, against the same schedule. Low is better.

- Reference team: the mean SP+ rating of the season's top 25 teams.
- Game win probability: `Phi((reference - opponent - home) / 17)`, where 17
  points is the spread of a game's margin around its expected value and `home`
  is 2.5 points when the reference team would play away, -2.5 at home and 0 at
  a neutral site. (E8's margin model uses the same normal shape,
  [ADR 0006](0006-composite-to-margin-and-win-probability.md).)
- An opponent with no rating (lower division) is rated 7 points below the
  lowest-rated team.
- Wins over the whole schedule follow a Poisson-binomial distribution. SOR is
  the chance of at least the team's number of wins. A tie counts as no win.
- Only teams with a rating have an SOR.

SP+ is stored as the stat `team.sp_rating`, fetched in the existing team
season stats sync as a third request. SOR cannot be one SQL expression, so it
is computed in Python per season on demand (about 130 teams of 12 games) and
handed to the database as constants for sorting.

**No lookahead.** SP+ is a season-to-date snapshot, so SOR and the rating are
descriptive. As-of-week rankings list them as unavailable, and predictive
models must not use them. Nothing here changes what picks read.

## Consequences

- One more CFBD call per team-season-stats run: 3 per run, 3 per season for a
  backfill, about 45 a month at most while weekly runs are in season. Season
  fill grows by one call.
- SP+ is not synced for lower-division teams, so FCS teams have no SOR.
- Tuning constants (17, 2.5, 7, 25) live in
  `stats/services/strength_of_record.py`.
