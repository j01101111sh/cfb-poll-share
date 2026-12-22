# Simulating a model as of a past week

A model's owner can freeze it at a past week and ask: "how good would this model have been from that point on?" The simulation rates every team once, from games before week W, estimates every regular-season game from week W onward with that one rating, and puts the estimates next to how the games finished.

A simulation is **not a tracked pick**. It writes no pick, no graded score and no model summary, so it never reaches the scorecard, the leaderboard, the model's record or its lock state. Every result carries the badge "Simulation, not a tracked pick".

## Using it

- **Web:** on your own model's page, open the Activity tab and use "Simulate as of a past week". Pick the year and week (week 2 or later). The run is a background task and the result page refreshes itself until it finishes.
- **Command line:** `uv run python manage.py simulate_model --model=<slug> --season 2025 --week 5`

Only the model's owner can start or open a run; staff cannot. There is one run at a time per user and at most 10 starts an hour (`simulation_runs.py`). Results are kept in the cache for 24 hours, not the database, so there is no migration and nothing to clean up.

## What it shows

A chart of the average estimated margin against the average actual margin by week sits above the table, with the same numbers in a small table. Below that, one row per game: the estimate (team and margin), win probability, final score, win or loss, and the spread error (final margin minus estimated margin). The Vegas line at kickoff and the higher-ranked AP team are in the row drawer. The summary has straight-up accuracy, Brier score, log loss and margin MAE, plus straight-up accuracy for the Vegas favorite and the AP higher-ranked team on the games where they made a call. Games that are not final yet, or that have a team the model could not rate, are counted and left out of the numbers.

## No lookahead

- Ratings use `rankings.services.as_of`: only games that kicked off strictly before the first kickoff of week W. Stats with no game-level source (yards allowed, for example) are held out, as in [as-of-week rankings](ranking-as-of.md). The model's game filter and recency weighting are honored because the same build path is used.
- `k` and `sigma` are fitted on seasons before the simulated one (`parameters.compute_parameters`), never taken from the model's stored values, which may have seen later games. With too little history the documented defaults apply.
- Estimating and grading are two modules. `simulation_estimates.py` loads games with their score columns deferred and never reads a final; only `simulation_grading.py` joins finals, the Vegas line and the poll.
- Week 1 is refused (nothing to learn from), as is a week that has not started.

The estimator itself (`game_estimates.py`) is shared with the rest-of-season simulator. A rolling week-by-week re-run is already covered by [backtests](backtests.md); this page covers the single frozen version.

## Quota

No CFBD calls. Everything comes from the local warehouse.
