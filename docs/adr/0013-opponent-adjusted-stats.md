# 0013. Opponent-adjusted stats

- Status: Superseded by 0017
- Date: 2026-12-12
- Issue: #501
- Deciders: `j01101111sh`

## Context

A raw per-game number says little about a team that played a weak schedule.
#501 adds opponent-adjusted versions of game-level stats (points and yards,
for and against) so a user can build a computer-style rating in the ranking
builder.

ADR 0005 and the decision of 2026-12-04 say a derived ratio is a SQL
expression, computed on read and never stored. An adjusted stat cannot be one:
a team's number depends on its opponents' numbers, which depend on theirs, so
it is the solution of a system of equations over the whole game graph.

Constraints:

- **Model integrity.** The solve may read only games that kicked off before
  the as-of cutoff. A game at or after it must change nothing.
- **Quota.** No CFBD calls; page requests never call CFBD.
- **Rankable.** Leaderboards and the builder sort by the stat, like any other.

## Options considered

### Option A: Store solved values per week

- Con: a second copy of the truth that goes stale when a game is resynced,
  and a table to migrate and back up. ADR 0005 avoids this on purpose.

### Option B: Solve in Python per season and cutoff, hand to SQL as constants (chosen)

This is how strength of record and conference strength already work
(`derived_sql._PER_SEASON`). The solve runs on demand and the ranking cache
(keyed by config, cutoff and latest sync run) holds the result.

- Pro: nothing stored, nothing to invalidate, same wiring as existing
  per-season stats.
- Con: a solve costs a pass over the season's games on a cold cache.

### Option C: Closed-form least squares (numpy)

- Con: a new dependency for a problem that a short loop solves exactly
  enough with a few hundred teams and a few thousand games.

## Decision

Option B, with these rules.

1. **Model.** For one metric, each team-game is `y = mu + off[team] +
   def[opponent]`, where `mu` is the mean over all games. Offense and defense
   are shrunk toward zero with a ridge term of `RIDGE_GAMES` pseudo-games, so a
   team with few games (early weeks, or one game against a strong team) is
   pulled toward average instead of exploding. Solved by alternating updates
   until the largest change is below `TOLERANCE`, or `MAX_ITERATIONS`.
2. **Output.** `mu + off` is what the team would score against an average
   defense; `mu + def` is what an average offense would score against the
   team (lower is better for a defense). Both are per game.
3. **Metrics.** Points, total yards, passing yards, rushing yards. Yards use
   the box scores of both teams in the game; points use the game result.
4. **No lookahead.** The loader reads only counted games with `start_date`
   strictly before the cutoff (games with no kickoff time are dropped), the
   same rule as conference strength. A test proves a later game changes
   nothing.
5. **Not stored.** Values are never persisted as season truth.
6. **Left out on purpose.** No home-field term, no garbage-time filter and no
   per-play rates (CFBD box scores give counts per game, not plays). Games
   against teams outside the warehouse's FBS/FCS cohort do not exist, so they
   cannot inform the solve. A game filter (FBS only, last N) makes the stats
   unavailable, as it does for conference strength.

## Consequences

- Eight new stat definitions (family `opponent_adjusted`), rankable like other
  derived stats and usable in rankings, as-of weeks and backtests.
- The staged-ranking page counts them as opponent-adjusted.
- Any future change to the model (home field, per-play rates) is a new ADR.
