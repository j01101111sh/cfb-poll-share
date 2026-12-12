# Opponent-adjusted stats (#501)

A raw per-game number flatters a team that played a weak schedule. These stats
correct for who the team played, so they can be inputs to a computer-style
ranking in the builder. The decision is in
[ADR 0013](adr/0013-opponent-adjusted-stats.md). No migration, no CFBD calls,
and page requests never call CFBD.

Code: `stats/services/opponent_adjusted.py`.

## The stats

Eight team stats, for points, total yards, passing yards and rushing yards:

| Stat | Meaning | Better |
| --- | --- | --- |
| `team.adj_points_for` | Points per game against an average defense | higher |
| `team.adj_points_against` | Points per game an average offense scores against the team | lower |
| `team.adj_yards_for` / `_against` | The same, for total yards | higher / lower |
| `team.adj_passing_yards_for` / `_against` | The same, for passing yards | higher / lower |
| `team.adj_rushing_yards_for` / `_against` | The same, for rushing yards | higher / lower |

They show on leaderboards, sort in SQL like other derived stats, and are
available as ranking components, formula variables and stage inputs.

## The model

For one metric each team-game is `y = mu + off[team] + def[opponent]`. `mu` is
the average over every game of the season. A ridge term of four pseudo-games
shrinks offense and defense toward zero, so a team with one or two games is
pulled toward average rather than taking the whole result. It is solved by
alternating updates until the largest change is below 1e-7.

Points come from the game result. Yards come from the box scores of **both**
teams in the game, so a game missing either side's box score is skipped.

## As of a week

The solve reads only counted games that kicked off **strictly before** the
cutoff, and drops games with no kickoff time. A game at or after the cutoff
changes nothing, so the stats are available in as-of-week rankings, backtests
and models (`docs/ranking-as-of.md`). Tests:
`stats/tests/test_opponent_adjusted.py::test_no_lookahead_game_at_or_after_cutoff_changes_nothing`
and `rankings/tests/test_as_of_opponent_adjusted.py`.

## Limits

- No home-field term, garbage-time filter or per-play rate (box scores hold
  counts, not plays).
- A game filter (FBS only, last N) makes them unavailable, as for
  [conference strength](conference-strength.md); recency weighting does not
  apply to them.
- Early in a season the ridge term dominates, so values sit close to the
  league average until teams have played a few games.
- Not shown on team profile pages yet.
- Cost: one pass over a season's games per metric on a cold cache; results are
  cached with the ranking.
