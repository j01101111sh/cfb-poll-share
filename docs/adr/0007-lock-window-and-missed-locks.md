# 0007. Lock window, games with no kickoff time, and missed locks

- Status: Proposed
- Date: 2026-12-07
- Issue: #173 (E8-05)
- Deciders: `j01101111sh`

## Context

A pick is locked by creating it, and forward accuracy is only honest if no
pick is ever made, or changed, after kickoff. Locking also has to assume the
worker or scheduler can be down. Three questions are not settled by
[ADR 0003](0003-task-backend-and-scheduler.md) or
[ADR 0006](0006-composite-to-margin-and-win-probability.md):

1. When may a pick be made?
2. What is the deadline for a game whose start time is still to be decided
   (`start_time_tbd`)? CFBD gives a placeholder time of day, so only the date
   means anything.
3. What happens to a game whose window closes with no pick?

## Options considered

### Option A: lock at kickoff, drop games with no kickoff time

- Pro: simple.
- Con: a Saturday game still listed TBD would never be picked, and its date
  can pass without anyone noticing.

### Option B: a lock window that ends at the earliest possible kickoff

The window opens `LOCK_LEAD_MINUTES` before the deadline and closes at the
deadline. The deadline is the kickoff, or for a game with no kickoff time the
start of its date in UTC.

- Pro: one rule for every game; a TBD game is picked with data from before
  its date began, which is conservative.
- Con: a TBD game is picked a little earlier than strictly needed, with
  slightly staler data.

## Decision

Option B.

- **Window.** From `deadline - LOCK_LEAD_MINUTES` (included) to `deadline`
  (excluded). `LOCK_LEAD_MINUTES` is a runtime setting, 60 by default.
- **Deadline.** `start_date` for a game with a kickoff time. For
  `start_time_tbd`, midnight UTC at the start of the UTC date of `start_date`.
  No kickoff in the United States is earlier than that date's first UTC
  instant, so the rule can only lock early.
- **Recheck.** The pick is written in a transaction that locks the game row,
  rereads it, and checks the real clock is before the deadline, then checks no
  pick exists. A pick is never created or changed after the deadline, even if
  the sweep started on time.
- **Missed locks.** If the window closes with no pick, a `MissedLock` row
  records it (model, game, deadline). The game is excluded from that model's
  grading. The record is final: the game is never picked later, even if a sync
  moves the kickoff, because the model never committed in time. Cancelled
  games, and games that kicked off before the model was created, are not
  missed locks.
- **Idempotence.** `(model, game)` is unique for picks and for missed locks.

## Consequences

- E9 grading excludes a model's `MissedLock` games and counts them separately.
- E8-06 (moved, postponed and cancelled games) builds on the same recheck. A
  kickoff moved later after locking keeps its pick; one moved earlier is
  checked against the new deadline.
- A game with an unknown date is never locked until it has one.
- The sweep reads only the database, so it costs no CFBD calls.

## Addendum: schedule changes (E8-06)

A pick that its game's schedule outlives is voided, not edited: cancelled or
dropped games, a kickoff moved later by `POSTPONEMENT_HOURS` (24) or more, a
game losing its date, and a kickoff moved to before the pick was made all void
it. A smaller move later keeps the pick. A voided pick stays on record, is never
graded, and the game can be locked again before its new kickoff. See
[schedule-changes.md](../schedule-changes.md).

## Validation

Frozen-clock tests cover one second before the window opens, its opening, one
second before kickoff and the kickoff itself, plus a TBD game and two
concurrent sweeps.
