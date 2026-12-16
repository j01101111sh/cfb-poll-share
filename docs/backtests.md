# Historical calibration backtests

A backtest shows how a ranking recipe would have forecast a past season. It is
**not** a forward result: nothing is saved, so it can never count toward
forward accuracy or the predictive leaderboard.

```
uv run python manage.py backtest_model --ranking=<slug> --season 2024 \
    [--history 2019-2023] [--hfa 2.5]
```

## From the web (#500)

A ranking's owner can run the same backtest from the ranking page ("Backtest on
a past season", not shown for hand-ordered rankings). It runs as a background
task (`predictions/tasks/run_backtest.py`) and the result page refreshes itself
until it finishes. It is badged "Historical backtest, not on the leaderboard" and
calls `backtest.run_backtest`, so the no-lookahead rules below apply unchanged.

- Owner only: staff and other users get 403.
- One run at a time per user, and at most 10 starts an hour
  (`predictions/services/backtest_runs.py`). This is separate from the
  simulation cap.
- The report is kept in the cache for 24 hours, not the database, so there is no
  migration. Nothing is written to picks, graded scores or the leaderboard.
- A season with no finished games is refused. No CFBD calls.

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

## Before you save (#598)

The ranking builder (stat-weight rankings) can evaluate a recipe that is not
saved yet:

- **Agreement with the polls** sits under the live top 25. It compares the
  season-to-date order with the newest poll release of the season: the rank
  correlation over teams both place (1 is identical, 0 unrelated) and how many
  of the poll's top 25 are in the recipe's top 25. It is instant and reads
  only the local warehouse.
- **Backtest the latest season** and **Backtest the last 3 seasons** queue the
  same leak-free backtest as above, as a background task, and open a result page
  that updates itself when it finishes (the buttons post the recipe as a plain
  form submit; htmx attributes on them broke saving, so there is no in-place panel). The quick run fits `k` and `sigma` on the
  one season before the target; the long run on the two before each target.
  Both are badged "Historical backtest, not a forecast".
- Nothing is saved: no ranking, picks, grades or model. The recipe travels in
  the cached run for a day, and only the member who started it can open it.
  The caps of saved backtests apply (one at a time, 10 an hour).
- Not yet shown: against-the-spread accuracy, and the formula, game-points and
  multi-step builders (only the stat-weight builder has the buttons).
