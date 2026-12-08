# Cancelled, postponed and moved games

E8-06. Schedules change after picks are locked. A pick must never be graded
for a game it was not made for, or on information it did not have. Rules and
reasons are an addendum to [ADR 0007](adr/0007-lock-window-and-missed-locks.md).

## What happens

Each live pick (one that is not voided) is compared with its game as it stands now. `Pick.locked_deadline` is the lock
deadline the game had when the pick was made.

| What changed | Result |
| ------------ | ------ |
| Game cancelled (`Game.cancelled`) | Pick voided, reason `cancelled` |
| Unfinished game dropped from CFBD (`missing_from_feed`) | Pick voided, reason `removed` |
| Kickoff moved later by `POSTPONEMENT_HOURS` (default 24) or more | Pick voided, reason `postponed`; the model locks again |
| Game loses its date | Pick voided, reason `postponed` |
| Kickoff moved later by less than that | Pick and lock kept |
| Kickoff moved earlier, still after the pick was made | Pick kept |
| Kickoff moved earlier to at or before the pick was made | Pick voided, reason `locked_late`; the window is closed, so a `MissedLock` follows |

## Voiding

A void sets `Pick.voided_at` and `Pick.void_reason` once. Nothing else on the
pick changes and nothing is deleted, so the original forecast stays on record.
Voided picks are excluded from grading (`games_needing_grading`; with a voided and a live pick for one model, `grade_picks` grades the newest) and from the
model page's pick count. Only live picks are unique per model and game, so the
game can be picked again.

A game already graded was played, so a later kickoff move cannot void its picks.
Cancellation or removal after grading still does: the pick is voided and its
`GradeResult` is rewritten as an exclusion with reason `pick_voided`, metrics
cleared, so it leaves every aggregate.

## Re-locking

A voided game is an unpicked game again, so the normal sweep locks it when its
new window opens, before the new kickoff, using only data from before that
moment. The second pick's team snapshots have `lock_number` 2 so they sit
beside the first. If the new window closes with no pick, the usual
`MissedLock` is recorded. A cancelled game is never locked again, and is not a
missed lock.

## When it runs

- Every lock sweep, before it locks anything.
- On `kickoff_changed`, for that game, so a postponement is voided at once.
- After each successful sync, before grading is chosen, so a game played on its
  new date never grades an old pick.

Picks made before `locked_deadline` existed have none, and are only voided for
cancellation or removal. All of this reads the database only: no CFBD calls.

## Audit trail

Voids are logged (warning level) with the reason, the kickoff when locked and
the kickoff now, and `voided_at`, `void_reason` and each pick's `created_at`
record the void and the re-lock. The append-only `ModelAuditEvent` of E8-09
(#177) does not exist yet; when it lands it should record these two events.

## Settings

| Setting | Kind | Default |
| ------- | ---- | ------- |
| `POSTPONEMENT_HOURS` | runtime (admin or environment) | 24 |
