# 0006. Composite scores to predicted margins and win probabilities

- Status: Proposed
- Date: 2026-12-05
- Issue: #169 (E8-01)
- Deciders: `j01101111sh`

## Context

A ranking composite ([scoring.md](../scoring.md)) has no units: a z-score
composite is a weighted average of z-scores, a percentile composite runs 0 to
100. Predictive models (E8) must output a margin in points, because home-field
advantage (HFA) is entered in points, and because Vegas spreads and the polls
are compared in points and win probabilities (E9).

Constraints:

- Model integrity: nothing from after kickoff may reach a pick. Season stats
  are latest-value snapshots ([ADR 0005](0005-data-model-and-stat-storage.md)),
  so the composites that feed a forecast come from as-of data
  (`rankings/services/as_of.py`), never from season-to-date rows. Any fit of
  the constants below uses only seasons before the one being predicted.
- Real CFBD lines (recorded in E5-20, #313) are home-side: a negative spread
  means the home team is favored, and there is no consensus provider (Bovada,
  DraftKings and ESPN Bet). A predicted margin (home minus away) is therefore
  the negative of the spread, and E9 converts at the edge. Pick'em lines have
  not been seen in a recording.

## Options considered

### Option A: linear margin, normal CDF win probability

`margin = k * (home - away) + HFA`, `P(home wins) = Phi(margin / sigma)`.

- Pro: two fitted numbers, easy to explain, symmetric by construction.
- Pro: a margin and a probability stay consistent with each other.
- Con: assumes normally distributed errors, which is only roughly true.

### Option B: logistic win probability

`P = 1 / (1 + exp(-margin / s))`.

- Pro: similar shape, a common choice.
- Con: no better fit for football margins, and sigma is easier to read as
  points than `s`.

### Option C: fit probability directly, skip margins

- Con: loses the margin, which graders and Vegas comparisons need.

## Decision

Option A.

**Margin.** `margin = k * (home composite - away composite) + HFA`, always
home minus away. HFA is zero at a neutral site and the model's HFA otherwise
(default 2.5 points, set by the model author).

**k (points per composite unit).** Fitted as least squares through the origin
on games from seasons strictly before the target season, with HFA removed from
each non-neutral game's actual margin and the composites computed as of each
game's kickoff. The fit needs at least 200 such games. With fewer, or when the
fitted k is not positive, use the default: 10.0 for z-score composites and 0.35
for percentile composites (about 10 points per one team standard deviation).
The fitted values are stored with the model version so a forecast can be
reproduced.

**Win probability.** `P(home wins) = Phi(margin / sigma)`, where Phi is the
standard normal CDF. sigma is the residual standard deviation of the same fit
(divided by n - 1), default 13.5 points.

**Calibration.** The raw probability is what a pick stores and is never
overwritten. E9-06 measures calibration (reliability curves, Brier score) and
may add a monotone recalibration (isotonic or Platt) fitted on earlier
seasons, shown beside the raw value. It must not change which side is picked.

**Tie rule.** A predicted margin within 1e-9 of zero is a toss-up: the pick is
the home team, the probability is exactly 0.5, and the pick carries a
`toss_up` flag. E9 reports straight-up records with and without toss-ups. A
finished game with equal scores is not graded.

## Worked example

Model: z-score composites, k = 10.0, HFA = 2.5, sigma = 13.5. Home composite
0.80, away composite 0.20.

- At home: margin = 10.0 * (0.80 - 0.20) + 2.5 = **8.5**. P(home) =
  Phi(8.5 / 13.5) = Phi(0.6296) = **0.7355**. Pick home.
- Neutral site: margin = 6.0, P(home) = Phi(0.4444) = **0.6716**.
- Home 0.20, away 0.80 (home underdog): margin = -3.5, P(home) = **0.3977**.
  Pick away.

These numbers are unit tests in `predictions/tests/test_margin.py`, run
against `predictions/services/margin.py`.

## Consequences

- E8 models call `predictions.services.margin` after computing as-of composites
  and store `k`, `hfa`, `sigma` and whether they were fitted.
- A fit needs prior-season game results with as-of composites. Until enough
  seasons are backfilled, defaults apply, and the UI should say so.
- `fit_parameters` ignores any sample from the target season or later, which a
  test proves.
- E9 converts the margin to the spread convention: spread = -margin. A pick
  beats Vegas when the sign of (margin + spread) matches the actual result
  against the spread.

## Validation

The worked example and the fit behavior (recovering known k and sigma, default
fallback, no lookahead) are unit tests. The default k, sigma and HFA are
informed estimates, not fitted here, and should be checked against real
history once E5-15 data exists.
