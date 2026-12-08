# Per-pick grade results (E9-02)

`GradeResult` holds the graded outcome of one model's pick for one game.
There is one row per model and game (unique on the pair).

**Graded rows** have the final score, `actual_margin` (home minus away),
`su_correct`, `abs_margin_error`, `brier`, `log_loss`, `close_game`
(lock-time spread of 7 or less), the Vegas favorite and whether it won,
`agreed_with_vegas`, and the AP and CFP picks with whether each won. A
baseline field is null when that baseline made no call. The score hash is on
every row.

**Excluded rows** carry `exclusion_reason` and no metrics:

- `no_pick`: the model made an honest no_pick.
- `missed_lock`: the model missed its lock window. These have no `pick`.
- `voided`: the game ended tied, so there is no winner.

**No lookahead.** The Vegas line and poll ranks are read from the values
copied onto the pick when it locked, never from later syncs.

**Idempotent.** Results are upserted by model and game and every metric is
reset on each write, so grading the same score twice gives identical rows. If
the final score changed since the game was last graded, the game is re-graded
in place and a `GradeAuditEvent` records the old and new score. Aggregates are
queries over `GradeResult`, so they follow the re-grade with no extra step.

Games with only a no_pick, or only a missed lock, are also selected for
grading so the exclusion is recorded. Staff can read both tables in the admin
(read-only). A game that becomes cancelled after it was graded is not handled
here; that belongs with cancelled-game handling (#174).

The whole chain is exercised on a recorded season by the [replay harness](season-replay.md).
