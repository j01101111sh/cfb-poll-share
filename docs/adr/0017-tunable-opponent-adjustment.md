# 0017. Tunable opponent adjustment

- Status: Accepted
- Date: 2026-12-22
- Issue: #869 (options placement decided in #868)
- Deciders: `j01101111sh`
- Supersedes: [0013](0013-opponent-adjusted-stats.md)

## Context

ADR 0013 fixed the ridge penalty at four games, left out a home-field term and
per-play rates, and said any change to the model is a new ADR. #869 asks for a
choosable penalty, an optional home-field term and more adjusted stats.
Adjusted stats are shared: leaderboards show them as well as rankings and
predictive models.

Constraints are unchanged: no information from after the cutoff (the fitted
home value included), no CFBD calls, locked models never change.

## Options considered

### A. One site-wide admin setting

- Pro: simplest.
- Con: changing it changes every ranking and, unless copied into each recipe,
  the future picks of locked models. It is not in `config_hash`, so caches
  would serve stale results.

### B. Per ranking, fixed defaults for leaderboards (chosen, #868)

- Pro: the choice is part of the recipe, so the hash, caches, forks and model
  snapshots cover it.
- Con: more fields in three builders; a ranking and a leaderboard can show
  different values for the same stat.

### C. A site default plus per-ranking overrides

- Con: the site default has every problem of A.

## Decision

Option B. Everything in ADR 0013 stands (solved in Python per season and
cutoff, never stored, unavailable with a game filter, no garbage-time filter)
except:

1. **Penalty.** A ranking may set it from 0.5 to 20 games; default 4.
2. **Home field.** Optional, default off: `y = mu + off[team] + def[opponent] +
   home * side`, with `side` +1 at home, -1 away, 0 at a neutral site. `home` is
   one unpenalised value per metric, fitted from the games before the cutoff.
3. **More metrics.** Yards per play, success rate and PPA per play (per-game
   rates from the advanced box score's play counts), turnovers, sacks and first
   downs.
4. **Defaults are frozen.** With default options the ADR 0013 stats give the
   same values, recipes keep their hash and models made earlier keep them.

## Consequences

- Twelve new stat definitions.
- The play-based three depend on `FEATURE_GAME_EFFICIENCY`, whose response shape
  has not been checked against a real recording.
- A per-play rate weighs every game equally, whatever its play count.
- Any further change to the model is a new ADR.

## Validation

`stats/tests/test_opponent_adjusted.py` and
`rankings/tests/test_adjustment_options.py`: known-edge recovery, neutral
sites, no lookahead with the home term on, default equivalence and locked
models.
