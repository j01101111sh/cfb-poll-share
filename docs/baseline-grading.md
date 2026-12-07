# Grading against Vegas and poll baselines

`predictions/services/baselines.py` (E9-04) compares a model with three
baselines on the games where both made a pick. It builds on the pure metrics
in [evaluation-metrics.md](evaluation-metrics.md). There is no migration and
no CFBD call.

## Baseline picks

| Baseline | Pick | No pick when |
| --- | --- | --- |
| Vegas | Consensus favorite from the line as of lock time (`consensus_line`). | Spread is 0 (pick'em), or no line. |
| AP | Higher-ranked team in the latest AP poll known before kickoff. | Both teams unranked, or no poll known yet. |
| CFP | Same rule, but only the CFP poll for the game's own season type and week. | No CFP ranking that week, or both unranked. |

Ranked beats unranked. Polls hold only ranked teams, so a missing entry means
unranked.

## No lookahead

- The poll cut-off is the earlier of the lock time and kickoff. A poll known
  after that is never used. A game with no kickoff time gets no poll pick.
- A poll is "known" at `first_seen_at` for live picks (`PollTiming.LIVE`) and
  at `available_from` for backfills (`PollTiming.BACKFILL`), per ADR 0005. A
  backfill poll with no `available_from` is skipped.
- A poll for a later week than the game is never used. Regular season weeks
  sort before postseason.
- Vegas reads only lines fetched at or before lock time.

## Matched subsets

`compare_to_baseline` drops every game where the baseline made no pick, then
reports for the remaining games: `n`, the model's straight-up accuracy, the
baseline's accuracy on the same games, and the model's record on games where
the two disagreed. `grade_against_baselines` runs all three baselines for a
list of `GradedGame` (game, graded pick, lock time).

Choices to know: AP only (Coaches is stored but not a baseline here), and CFP
does not carry an earlier week's ranking forward.
