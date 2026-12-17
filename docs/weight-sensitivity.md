# How stable is this order?

A weighted ranking's order can hinge on the exact weights, or barely change
when they move. The sensitivity report (#597) shows which.

It appears in two places:

- in the ranking builder, under the live top 25 ("How stable is this order?");
- on a saved weighted ranking, at `/r/<slug>/stability/`, linked from its page.

## What it does

Each stat's weight is cut by 25% and raised by 25% in turn (weights are
renormalised, as always) and every team is scored again on the same stat
matrix. For the baseline top 25 it then reports:

- per team: the largest shift in place any nudge causes, a label, and the stat
  and direction that moves it most;
- per stat: how many top-25 teams move at all, the biggest move, and how many
  new teams enter the top 25.

| Label    | Largest shift |
| -------- | ------------- |
| Stable   | 0 or 1 place  |
| Moderate | 2 to 3 places |
| Fragile  | more than 3   |

The thresholds are constants in `rankings/services/sensitivity.py`.

## Cost and limits

`2 x stats` scorings of one matrix, which is read once, so a few milliseconds
of Python per stat plus one set of warehouse reads. At most 15 stats. No CFBD
calls and nothing is saved.

Only stat-weight rankings have weights to nudge. Formula, game-points,
multi-step, hand-ordered, consensus and adjusted rankings are not covered. With
a game filter or recency weighting the report uses box scores season to date, as
the ranking does, and leaves out stats with no game-level source.
