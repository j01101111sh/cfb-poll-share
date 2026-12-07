# Historical calibration backtests (E9-06)

A backtest shows how a ranking recipe would have forecast a past season. It is
**not** a forward result: nothing is saved, so it can never count toward
forward accuracy or the predictive leaderboard.

```
uv run python manage.py backtest_model --ranking <slug> --season 2024 \
    [--history 2019-2023] [--hfa 2.5]
```

## How it avoids lookahead

- Each week is ranked with `rankings.services.as_of` from box scores of games
  that kicked off **before the first kickoff of that week**. Season-final stats
  are never read. Week 1 has no earlier games, so it is skipped.
- `k` and `sigma` are fitted ([ADR 0006](adr/0006-composite-to-margin-and-win-probability.md))
  on earlier seasons only. With fewer than 200 games, or no earlier seasons,
  the documented defaults apply and the report says so.
- A stat with no game-level source (such as yards allowed) is listed under
  "Left out", never filled from season data; the other weights are rescaled.

## What it reports

Straight-up accuracy, Brier score, log loss and margin MAE
(`predictions.services.metrics`), plus the fitted `k`, HFA and `sigma`
(`backtest.fit_history` fits them on their own, for E8-01). The raw win
probability is scored as is; no recalibration is applied yet.

## Quota

The command makes no CFBD calls. Seasons without finished games are listed
with their cost from the backfill planner (`cfbd_backfill --seasons ... --dry-run`
shows the full plan); load them first, then run the backtest.
Regular-season games only.
