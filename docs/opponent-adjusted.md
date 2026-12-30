# Opponent-adjusted stats

A raw per-game number flatters a team that played a weak schedule. These stats
correct for who the team played, so they can be inputs to a computer-style
ranking in the builder. The decision is in
[ADR 0017](adr/0017-tunable-opponent-adjustment.md), which replaces
[ADR 0013](adr/0013-opponent-adjusted-stats.md). No CFBD calls, and page
requests never call CFBD.

Code: `stats/services/opponent_adjusted.py`.

## The stats

Twenty team stats. The first eight cover points, total yards, passing yards and
rushing yards:

| Stat | Meaning | Better |
| --- | --- | --- |
| `team.adj_points_for` | Points per game against an average defense | higher |
| `team.adj_points_against` | Points per game an average offense scores against the team | lower |
| `team.adj_yards_for` / `_against` | The same, for total yards | higher / lower |
| `team.adj_passing_yards_for` / `_against` | The same, for passing yards | higher / lower |
| `team.adj_rushing_yards_for` / `_against` | The same, for rushing yards | higher / lower |

And twelve more, from each team's box score:

| Stat | Meaning | Better |
| --- | --- | --- |
| `team.adj_yards_per_play_for` / `_against` | Yards per play | higher / lower |
| `team.adj_success_rate_for` / `_against` | Share of plays rated a success | higher / lower |
| `team.adj_ppa_for` / `_against` | PPA per play | higher / lower |
| `team.adj_turnovers_lost` / `_forced` | Turnovers given away / taken | lower / higher |
| `team.adj_sacks` / `_sacks_allowed` | Sacks made / taken | higher / lower |
| `team.adj_first_downs_for` / `_against` | First downs | higher / lower |

Yards per play, success rate and PPA need play counts from the advanced box
score ([game efficiency](game-efficiency.md), `FEATURE_GAME_EFFICIENCY`). Until
those are synced they are empty on leaderboards and listed as unavailable in
rankings read from box scores.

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

## Options

A weighted, formula or multi-step ranking can change how its adjusted stats are
solved. Leaderboards always use the defaults.

- **Penalty** (`adjust_penalty`): the ridge term in games, 0.5 to 20, default 4.
  Higher pulls a team with few games harder toward average.
- **Home-field term** (`adjust_home_field`, off by default): each team-game
  becomes `y = mu + off + def + home * side`, with `side` +1 at home, -1 away
  and 0 at a neutral site. `home` is fitted per metric, without a penalty, from
  the same games. The stats then describe a neutral field.

Non-default options are part of the config hash, so cached results are never
shared, and are copied into a model's snapshot, so editing the ranking never
changes a model. Recipes carry them only when set.

## As of a week

The solve reads only counted games that kicked off **strictly before** the
cutoff, and drops games with no kickoff time. A game at or after the cutoff
changes nothing, so the stats are available in as-of-week rankings, backtests
and models (`docs/ranking-as-of.md`). Tests:
`stats/tests/test_opponent_adjusted.py::test_no_lookahead_game_at_or_after_cutoff_changes_nothing`
and `rankings/tests/test_as_of_opponent_adjusted.py`.

## Limits

- No garbage-time filter.
- A game filter (FBS only, last N) makes them unavailable, as for
  [conference strength](conference-strength.md); recency weighting does not
  apply to them.
- Early in a season the ridge term dominates, so values sit close to the
  league average until teams have played a few games.
- Not shown on team profile pages yet.
- Cost: one pass over a season's games per metric on a cold cache; results are
  cached with the ranking.
