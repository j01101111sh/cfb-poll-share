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

## Computer ratings and the BCS-style formula (#460)

`predictions/services/rating_baselines.py` adds five more baselines, graded
straight up like AP and CFP: SP+, FPI, SRS, Elo and the BCS-style formula from
[bcs-comparison.md](bcs-comparison.md).

| Baseline | Call | No call when |
| --- | --- | --- |
| SP+, FPI, SRS, Elo | The higher-rated team. No home-field adjustment, no margin conversion. | A team is missing from the snapshot, or the ratings are equal. |
| BCS-style | The higher score: the mean of the AP share, Coaches share and computer share, using the polls in force and the rating snapshots known at lock time. Components with no data are left out. | Equal scores, or no component at all. |

The calls are saved on the pick when it locks (`Pick.baseline_calls`, JSON,
home is true) and graded into `GradeResult.baseline_won` when the game is
final, so a re-grade never reads newer data. The scorecard tallies them from
those results (one extra section under "Straight up"); they are not in the
season or week summary counts, so the accuracy chart does not show them.

No lookahead: ratings come from `release_before(lock)`, which only returns a
snapshot stored strictly before the lock. CFBD serves only the latest ratings,
so a backfilled or replayed season has snapshots stored after its games and
gets no rating calls. Those games are left out rather than graded on hindsight.
Rating and BCS-style grading therefore only fills in for picks locked live,
after the ratings sync has been running. Picks locked before this change have
no calls.
