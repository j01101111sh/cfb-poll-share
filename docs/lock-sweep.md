# Locking picks before kickoff

E8-05. A pick is locked by being created, and it may only be created before
kickoff. Rules and reasons: [ADR 0007](adr/0007-lock-window-and-missed-locks.md).

## The lock window

Each game has a deadline: its kickoff, or for a game with no kickoff time
(`start_time_tbd`) the start of its date in UTC. The window runs from
`LOCK_LEAD_MINUTES` (runtime setting, default 60) before the deadline, included,
to the deadline, excluded.

## The sweep (`predictions.lock_sweep`)

A recurring task on the `locks` queue, every `LOCK_SWEEP_INTERVAL_MINUTES`
(default 5; an environment setting, read when the scheduler starts). For each
model that is not retired it:

0. voids picks that a schedule change invalidated ([schedule-changes.md](schedule-changes.md)),
1. calls `generate_picks` for games whose window is open (deadline within the
   lead), and
2. records a `MissedLock` for every tracked game whose window closed with no
   pick.

It reads only the database: no CFBD calls and no quota use. A failure for one
model is logged and the others still run. Running it twice, or two at once, is
safe: `(model, game)` is unique, and each pick is written in a transaction that
locks the game row and rereads it.

## The recheck

Inside that transaction, before the pick is written, the game is read again
and the real clock must still be before its deadline. So a pick is never
created or changed after kickoff, even if scoring was slow, a sync moved the
kickoff earlier, or the clock passed kickoff while the sweep ran.

## Missed locks

`MissedLock(model, game, deadline, detected_at)` says the window closed with no
pick (worker or scheduler down, or the model started tracking too late). The
game is excluded from that model's grading and is never picked later, even if
its kickoff moves. Cancelled games and games that kicked off before the model
existed are not recorded.

## Backup tasks

Where the task backend can defer work (`supports_defer`), `lock_game(game_id)`
tasks are queued with `run_after` set to each game's window opening. They are
queued when a non-status sync completes (games in the next 8 days) and when a
kickoff changes. A backup task just runs the sweep at the right moment, so a
stale or duplicate one does nothing. They cover a scheduler that is down while a
worker is up. With the immediate backend (tests) nothing is deferred.

## If the worker is down

Overdue tasks run as soon as the worker is back (ADR 0003), but a window that
has already closed is a missed lock. Nothing is picked after kickoff.

## Settings

| Setting | Kind | Default |
| ------- | ---- | ------- |
| `LOCK_LEAD_MINUTES` | runtime (admin or environment) | 60 |
| `LOCK_SWEEP_INTERVAL_MINUTES` | environment, read at scheduler start | 5 |
