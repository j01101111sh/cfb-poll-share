# 0012. Provisional probabilities in season projections

- Status: Proposed
- Date: 2026-12-11
- Issue: #502
- Deciders: `j01101111sh`

## Context

#502 projects the rest of a season from a predictive model: expected wins,
bowl eligibility, undefeated odds and conference race odds. That needs a win
probability for every unplayed game, including games that are weeks away and
have not locked. ADR 0006 defines the probability a model *locks* before
kickoff. A projection uses the same formula, but for games the model has not
committed to.

Constraints:

- **Model integrity.** A projection must not leak into a pick or a grade, and
  must not use anything from after the moment it is computed.
- **Quota.** No CFBD calls. Page requests never run a simulation.
- **Reproducibility.** The same inputs and seed give the same numbers, so the
  simulation is testable.

## Options considered

### Option A: Re-rate teams as simulated games finish

- Pro: closer to how a real season evolves.
- Con: slow, and a second rating model to explain. Out of proportion for a
  first version.

### Option B: One frozen set of ratings, per-game probabilities (chosen)

Score every team once, from games that kicked off before the projection's
`as_of` moment, and forecast each remaining game with the model's margin
parameters (ADR 0006). The probabilities do not change during the simulation.

- Pro: simple, explainable, and the same per-game estimates serve other
  features (`predictions/services/game_estimates.py`).
- Con: understates uncertainty, because a team's strength does not move as
  its simulated season unfolds.

## Decision

Option B, with these rules.

1. **Provisional.** A probability for a game that has not locked is
   *provisional*. It is labelled as a projection wherever it is shown.
2. **Never graded, never ranked.** A projection is stored in its own table
   (`SeasonProjection`). It creates no `Pick`, `GradeResult`, snapshot or
   summary, never appears on the leaderboard, and never locks a model.
3. **Frozen ratings, no lookahead.** Ratings use only games that kicked off
   strictly before `as_of`. Games already completed count as facts in the
   standings; games not completed are simulated. A later sync changes a
   projection only by recomputing it.
4. **Parameters.** Use the model's stored `k` and `sigma`, or the documented
   defaults before its first pick (as the preview does).
5. **Unscored sides are not guessed.** A game where either team is unscored is
   left out of the simulation and counted. A team with such games gets no
   undefeated odds, and its bowl odds are a lower bound.
6. **Seeded and reproducible.** The generator is a seeded `random.Random`. The
   seed and run count are stored with the result. This is the one place the
   project's `secrets` rule does not apply: nothing here is a secret, and
   reproducibility is the point.
7. **Computed in a task and cached.** A task runs about 5,000 runs and stores
   the result. A page request only reads it.
8. **No CFBD calls.**

## Consequences

- A projection is only as current as its last run, so every page shows when it
  was computed.
- Ratings that do not move make outcomes too tight, especially early in the
  season. Option A would be a new ADR.
- Games with a lower-division opponent are not stored (Josh, 2026-12-07), so a
  team's win total counts only games in the warehouse.

## Validation

`test_season_simulation.py` checks seeded reproducibility and the odds on
hand-made schedules, `test_season_projection.py` proves no lookahead and that
nothing is graded, and `test_projection_views.py` covers permissions.
