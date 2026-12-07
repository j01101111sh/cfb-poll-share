# Evaluation metrics

`predictions/services/metrics.py` holds the pure functions that score graded
picks (E9-03). The grader (E9-02) and the baseline matcher (E9-04) build
`GradedPick` values and call them. There is no database access and no
migration.

## Input

A `GradedPick` is one pick on a finished game with a decided winner:

| Field | Meaning |
| --- | --- |
| `pick_home` | The model picked the home team. |
| `actual_home_margin` | Home score minus away score. Never zero. |
| `home_win_probability` | Optional, 0 to 1. Only for models that output it. |
| `predicted_margin` | Optional, home minus away. Only for models that output it. |
| `spread` | Optional lock-time Vegas spread, CFBD convention (home side, negative favors home). |

Cancelled games (completed with no scores) and tied games are not graded, so
callers leave them out. A tied margin raises `ValueError`.

## Metrics

Each returns its sample size next to its value. With no eligible picks the
value is `None` and `n` is 0, never 0.0.

- **Straight-up accuracy**: correct picks divided by graded picks.
- **Close-game accuracy**: straight-up accuracy where `abs(spread) <= 7`.
  Picks with no spread are left out.
- **Vegas disagreement record**: wins and losses where the pick differs from
  the Vegas favorite. Picks with no spread, and pick'em lines (spread 0, no
  favorite), are left out.
- **Brier score**: mean squared error of the home win probability. A constant
  0.5 scores 0.25.
- **Log loss**: mean negative log likelihood, probabilities clipped to
  `[1e-15, 1 - 1e-15]`.
- **Margin MAE**: mean absolute error of the predicted margin, in points.

The last three count only picks where the model gave a probability or a margin,
so their `n` can be smaller than the straight-up `n`.
