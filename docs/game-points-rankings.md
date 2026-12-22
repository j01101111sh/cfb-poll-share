# Game-points rankings

A game-points ranking scores each team game by game. The owner writes a set of
**rules**, each worth some points (negative allowed). In every completed game a
team earns the points of each rule that applies to it, and the ranking orders
teams by the **average per game** or the **total**. It is an ordinary ranking:
permalink, gallery entry, forks, exports, and the poll and computer-rating
comparison columns all work as they do for a formula ranking.

Create one at `/rankings/new/points/` ("Game points" in the
rankings page type grid). The owner edits it at `/rankings/<slug>/points/`. Only the owner may
edit it or make it predictive.

## Rules

| Kind | Applies when | Fields |
| --- | --- | --- |
| Win / Lose | The team's final score is above / below the opponent's | points |
| Reach a stat level | The team's own box-score value is at least / at most a level | stat, comparison, level, points |
| Beat the opponent in a stat | The team has more / fewer of a stat than the opponent | stat, comparison, points |
| Score margin in a range | team score minus opponent score is at least *from* and below *up to* (either may be blank) | from, up to, points |

| Any game (catch-all) | always | points |

A rule can also carry **conditions** and sit in a **tier** (below).

Stats are the team stats the box-score sync stores per game (yards, turnovers,
sacks, ...). Season-only stats such as yards allowed are not offered. A scheme
holds up to 20 rules and each is worth between -1000 and 1000 points. A rule
outside a tier cannot be worth 0.

## Conditions

A rule applies only when its own test and **every** condition it sets hold.

| Condition | Holds when | Known from |
| --- | --- | --- |
| Result | the team won / lost (stat, margin and catch-all rules; win and lose rules already say) | the final score |
| Close loss | the team lost by 1 to *n* points; *n* is editable and defaults to 8 | the final score |
| Venue | at home, away or at a neutral site | `Game.neutral_site` and the side |
| Opponent record | more wins than losses (0-0 is not winning) | its same-season games that kicked off **before** this one |
| Opponent conference | Power 4, Group of Five, or one named conference | its `TeamSeason` that season |
| Opponent level | FBS or FCS | its `TeamSeason` that season |
| Opponent poll rank | ranked at or better than a number in the AP, Coaches or CFP poll | the newest poll **stored by kickoff** (`first_seen_at`, as `poll_in_force`) |
| Opponent conference strength | at least / at most a share from 0 to 1 | [conference strength](conference-strength.md) from games before this kickoff |

Power 4 is the definition in the opponent filter (ACC, Big Ten, Big 12, SEC,
the Pac-12 through 2023, and Notre Dame). **Group of Five** here means any other
FBS conference, not the independents, so the Pac-12 falls in it from 2024.

A fact that is unknown fails its condition. In particular, **a season synced
after it was played has no poll that was stored by kickoff**, so poll-rank
conditions earn nothing for those games. A game with no kickoff time has no
record, poll or strength facts.

Strength of record is not offered: it is built on a season-to-date SP+ snapshot
([ADR 0008](adr/0008-strength-of-schedule-and-record.md)).

## Tiers

Rules with the same tier number are alternatives: in each game, the first one
in the rule list that applies earns its points and the rest are skipped. Other
tiers, and rules with no tier, still add up. For "4 for beating a team with a
winning record, 2 for any other win":

1. Tier 1, Win the game, opponent has a winning record: 4
2. Tier 1, Win the game: 2

## Decisions

- **Average or total.** The default is the average per game, so a team with a
  bye or fewer games played is not behind. A bye adds no game and no points.
- **Which games.** Completed, not cancelled, with both final scores. Only
  teams in the ranking's cohort are ranked; opponents may be anyone.
- **Missing box scores.** Win, loss and margin rules need only the final
  score. A stat rule earns nothing in a game where the team's value (or, for a
  comparison with the opponent, either value) is missing.
- **Ties.** Equal scores share a rank (1, 2, 2, 4). A tied game is neither a
  win nor a loss.
- **Computed in Python.** Rules compare two teams' values in one game, so the
  engine (`rankings/services/game_points.py`) reads the games and box scores in
  two queries and adds them up. Results are cached per recipe, cutoff and data
  version like formula rankings. Page requests never call CFBD.
- **Deferred.** Multipliers that scale points by opponent or venue.

## As of a week, and no lookahead

Choosing an earlier poll week ranks teams using only games that **kicked off
strictly before the week's first kickoff**. A game with no start date never
counts. The latest week uses every completed game so far. This is the same
cutoff rule as `rankings.services.as_of`; as there, a game that kicked off
before the cutoff counts even if it was still being played at that moment.

## Predictive models

"Make predictive model" works on a game-points ranking. The snapshot holds the
aggregation and every rule by value (with its wording), so editing the ranking
never changes a model, and a locked model never changes. To pick a game the
model scores teams with only games before that game's cutoff, then standardizes
the scores to z-scores so the margin model (ADR 0006) reads them like any other
composite. The no-lookahead tests are in `rankings/tests/test_game_points.py`
and `rankings/tests/test_points_builder.py`.

## Storage

`RankingConfig.mode = "points"`, `RankingConfig.aggregation`, and one
`PointsRule` row per rule. The config hash covers the aggregation and the
rules, with their conditions and each tiered rule's place in its tier; the order
of untiered rules does not matter. Forking, recipes and model snapshots copy
them.
