# From ranking to graded prediction

An overview of the whole path, in order. Each step links to the page that holds
the detail. This page does not repeat it.

```mermaid
flowchart TD
    subgraph data["1. Data (background syncs only)"]
        SYNC["CFBD sync<br/>games, stats, polls, lines"]
    end

    subgraph rank["2. Ranking"]
        RECIPE["Recipe<br/>stats, weights, normalization,<br/>missing policy, filters"]
        COMPUTE["Compute as of a moment<br/>games strictly before the cutoff"]
        SCORES["Composite score per team"]
        RECIPE --> COMPUTE --> SCORES
    end

    subgraph model["3. Predictive model"]
        CLASSIFY["Owner makes the ranking predictive<br/>frozen recipe + HFA"]
        DRAFT["Draft: k and sigma not set yet"]
        LOCKED["Locked at the first pick<br/>immutable, edits fork"]
        CLASSIFY --> DRAFT --> LOCKED
    end

    subgraph sweep["4. Lock sweep (every few minutes, database only)"]
        WINDOW["Window opens: kickoff minus lead"]
        PICK["Score both teams as of now<br/>margin, win probability<br/>copy Vegas line and poll ranks"]
        NOPICK["no_pick with a reason<br/>when a team cannot be scored"]
        MISSED["Window closed with no pick:<br/>MissedLock, game left out of grading"]
        WINDOW --> PICK
        WINDOW --> NOPICK
        WINDOW -. "kickoff passed" .-> MISSED
    end

    subgraph grade["5. Grading"]
        GRADE["grade_game once per model and game<br/>after a sync with a final score"]
        SUMMARY["Scorecards, leaderboards, summaries"]
        GRADE --> SUMMARY
    end

    SYNC --> COMPUTE
    SCORES --> CLASSIFY
    LOCKED --> WINDOW
    PICK --> GRADE
    SYNC -- "sync_completed" --> GRADE
```

Dashed means the failure path. Nothing from after kickoff may reach a pick or a
baseline (the `model-integrity` rule).

## 1. Data

Only background syncs call CFBD, through the single client. Page requests never
do. A sync that finishes `succeeded` also starts grading (step 5). See
[ingestion](ingestion.md) and [sync framework](sync-framework.md).

## 2. Ranking

A ranking is a recipe: weighted stats, a normalization (z-score or percentile),
a missing-data policy and game filters. Computing it "as of" a moment uses only
games strictly before that moment, and stats with no game-level source are
unavailable rather than filled from season totals. The result is a composite
score per team. See [scoring](scoring.md), [ranking as of](ranking-as-of.md) and
[recipe JSON](recipe-json.md). Manual, consensus and adjusted rankings cannot be
made predictive.

## 3. Predictive model

The ranking's owner makes it predictive. The model is a frozen copy of the
recipe plus a home-field advantage. `k` (points of margin per composite point)
and `sigma` (typical margin error) are fitted or defaulted once, at the first
pick, and never refitted. The first pick locks the model. After that the recipe,
HFA, `k` and `sigma` cannot change, and an edit forks a new version. See
[predictive models](predictive-models.md) and
[ADR 0006](adr/0006-composite-to-margin-and-win-probability.md).

## 4. Lock sweep

A game's lock window opens `LOCK_LEAD_MINUTES` before its deadline and closes at
the deadline, which is kickoff (or the start of the date in UTC when the game
has no kickoff time). The sweep makes a pick for every active model and every
game in an open window with no pick yet. Creating the pick is the lock: the game
row is locked and the real clock rechecked in the same transaction, so nothing
is written after kickoff. The pick stores the scores, the Vegas line and the poll
ranks it used, so later syncs cannot change it.

If a team cannot be scored the sweep records a `no_pick` with a reason. If the
window closes with no pick (worker down, or the model started tracking too late)
it records a `MissedLock`, and that game is left out of the model's grading and
never picked later. The ops dashboard lists the last 7 days of missed locks. See
[lock sweep](lock-sweep.md), [picks](picks.md),
[schedule changes](schedule-changes.md),
[operations dashboard](operations-dashboard.md) and
[ADR 0007](adr/0007-lock-window-and-missed-locks.md).

## 5. Grading

When a sync succeeds, each final game with a pick whose score hash is new or
changed is graded once per model and game, using the values copied onto the pick
(no lookahead). Ties void, and score corrections are audited. Season and weekly
summaries refresh after each game. Missed locks, no picks, cancelled and voided
games are excluded, not counted as wrong. See [grading chain](grading-chain.md),
[grade results](grade-results.md), [baseline grading](baseline-grading.md) and
[model scorecard](model-scorecard.md).
