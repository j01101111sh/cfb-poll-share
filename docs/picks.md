# Team score snapshots and picks

E8-04. `predictions.services.picks.generate_picks(model)` makes a pick for
every game the model tracks and has not picked yet. It is a system action (no
user), safe to repeat, and never calls CFBD.

## What it does for one game

1. **Cutoff.** The cutoff is `now`, which is before kickoff because only games
   kicking off after `now` are picked. Both teams are scored from games that
   kicked off strictly before the cutoff (`rankings.services.as_of`), using the
   model's frozen `config_snapshot`, not the ranking. Season stats are never read.
   Stats with no box-score source are left out and listed in the snapshot.
2. **Snapshot.** One `TeamScoreSnapshot` per team: score, per-stat
   contributions, the cutoff and the data version (`sync_run`, the newest
   non-status sync run for the season).
3. **Forecast.** `margin = k * (home - away) + HFA` and `P = Phi(margin / sigma)`
   from [ADR 0006](adr/0006-composite-to-margin-and-win-probability.md). A
   neutral-site game stores `hfa_applied = 0`. An exact zero margin is a
   toss-up: home pick, `p = 0.5`.
4. **Context copied by value.** The consensus line known at `now`
   (`spread`, favorite, provider or `median:N`, fetch time), and the AP and CFP
   ranks from the newest poll of each type that our sync had stored by `now`
   (`first_seen_at`). Unranked teams and missing polls are null.
5. **No pick.** If either team cannot be scored (no earlier games, outside the
   cohort, too little data) the row is `no_pick` with a reason
   (`home_unscored`, `away_unscored`, `both_unscored`) and no margin. A
   database constraint keeps picks and no-picks from mixing.

Games that are finished, cancelled (completed with no scores) or kicking off
before the model was created are skipped. `before=` limits how far ahead to look.

## Margin parameters

`k` and `sigma` are set the first time a model makes a pick
(`services/parameters.py`) and stored on the model with `params_fitted`. They
are never refitted, so a locked model stays reproducible.

- With fewer than 200 finished games in earlier seasons: the ADR defaults
  (`params_fitted = False`).
- Otherwise a least-squares fit on **earlier seasons only**. Each game's
  composites use games before the first kickoff of that game's week, never
  later than the game's own kickoff.

## Not here

Grading (E9), moved and cancelled games (E8-06) and the pages that show picks.
`generate_picks` is scheduled by the lock sweep: see [lock-sweep.md](lock-sweep.md).
A pick is only made inside its game's lock window and the window is rechecked
in the transaction that writes it.
