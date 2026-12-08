# Chaining grading to syncs (E9-01)

Grading runs because data arrived, not on its own clock.

1. A sync run that finishes `succeeded` sends `sync_completed` (a failed or
   partial run never does, so it enqueues nothing).
2. `predictions.receivers.enqueue_grading` asks
   `grading_queue.games_needing_grading(season, weeks_touched)` for final games
   with at least one real pick whose current score hash differs from the row in
   `GradedScore` (or that have no row). If any, it enqueues one
   `grade_games` task with their ids.
3. The task grades each game in its own transaction under a per-game
   PostgreSQL advisory lock (`pg_try_advisory_xact_lock`). A game locked by
   another task is skipped, and the hash is rechecked under the lock, so two
   tasks never grade one game at once.

The score hash covers the final home and away points of a game that is
completed, not cancelled and fully scored. Cancelled games, and games marked
completed without scores, have no hash and are never graded.

`grade_game` (E9-02, `predictions/services/grading.py`) writes one `GradeResult`
per model and game and records the graded score in `GradedScore`. See
[Per-pick grade results](grade-results.md), shown in the [game log](game-log.md).
No CFBD calls are made.
