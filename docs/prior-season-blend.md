# Blending last season into a ranking

Early in a season a few games say little, so week 3 rankings are mostly noise.
A weighted or formula ranking can blend in the **previous season** (`season - 1`)
so the order is steadier, and let that weight fade as games are played. The
option is off by default; existing rankings are unchanged.

Code: `rankings/services/prior_blend.py` (pure blend math), used by
`build_matrix` (`rankings/services/compute.py`) for season-to-date rankings and
by `build_as_of_matrix` (`rankings/services/as_of.py`) for a past week.
Migration: `rankings/0009_prior_season_blend` (three columns on `RankingConfig`).
No CFBD calls: it reads the stats already in the warehouse.

## The option

| `prior_mode` | Prior weight `w` |
| --- | --- |
| `off` (default) | 0, current season only |
| `full` | 1: a prior game counts as much as a current game |
| `fixed` | `prior_weight` (0.01 to 1), the same all season |
| `decaying` | `prior_weight * max(0, 1 - games / prior_decay_games)` |

`games` is the number of games the team has played in the current season (before
the cutoff for a past week). So `decaying` with a weight of 1 and 6 games gives a
team with 0 games a weight of 1, after 3 games 0.5, and from 6 games on 0.

## The blend rule

The blend happens on the **stored inputs**, before derived stats are worked out
and before normalization:

- A total (yards, points, games, wins) becomes `current + w * prior`.
- A stat that is not a total (strength of schedule, strength of record,
  conference strength) becomes `(current + w * prior) / (1 + w)`.
- Derived stats (yards per game, win percentage, scoring margin) are then
  computed from the blended totals.

**Per-game and ratio stats blend the underlying sums, never two ratios.** A
team with 1,000 yards in 2 games this season and 3,600 in 12 last season, at
`w = 0.5`, has `(1000 + 1800) / (2 + 6) = 350` yards per game. Averaging the
two rates (500 and 300) would give 400 and ignore how little the current season
says. A total such as total yards is itself blended as a sum, so use per-game
stats when the teams have played different numbers of games.

## Teams with no prior data

When `w > 0`, a team needs a prior value for each stat. A stat the team has no
last-season value for is **missing**, and the ranking's missing-value policy
applies (leave the team out, score as average, score as worst). A team missing
every stat, such as a new FBS member, is left out whatever the policy is, the
same as any team with no values. When `w` has reached 0 (a fading weight after
enough games) last season is not read for that team.

Last season is read for every team in this season's cohort, whatever its
classification was last year. Returning players, transfers and coaching changes
are **ignored for now**: a team's last season is its whole last season.

If the cohort has current teams but the previous season has no stats at all, a
warning is logged and nobody is scored.

## Last N games

Last N games with reach-back (`docs/game-filters.md`) is a different way to bring
last season in. It cannot be combined with this blend: a ranking uses one or the
other.

## Past weeks

The prior weight is a function of the cutoff: it uses each team's games that
kicked off before the cutoff. The prior data is the whole previous season (box
scores, only for stats with a game-level source, as for any past week), and
every game of it kicked off before this season began, so nothing from after the
cutoff can leak in. Week 1 can now be ranked, from last season alone.
`rankings/tests/test_prior_blend.py::test_no_lookahead_with_a_prior_season`
checks that games at or after the cutoff change nothing.

## Hash, cache and models

- The setting is part of `config_hash` only when it is on, and only the values
  the mode reads (`full` ignores the weight; only `decaying` reads the games), so
  every existing ranking keeps its hash and two recipes that score the same hash
  the same.
- Cache keys already contain the hash. A blended ranking's keys also carry the
  latest sync run id of the previous season (`:prior<id>`), so a new sync of last
  season gives a new key. Other keys are unchanged.
- **Predictive models** (`model-integrity`): the setting is copied into the
  model's frozen snapshot as `prior` (only when on) and read back at every
  cutoff, so it cannot change after locking; an edit forks a new version.
  `predictions/tests/test_prior_season_model.py` has the no-lookahead test.
- A fork copies the setting. Only the owner may edit it (the builders check
  `require_edit` as for any option).

## Builder

Weighted and formula builders have a "Prior year" section with the mode, weight
and number of games. The preview panel plots the weight by games played with
`<progress>` bars (no scripts or inline styles). Game-points, hand-ordered and
consensus rankings do not use it.

## Cost

A blended season-to-date ranking reads the previous season's stats once more
(one query for stored stats, plus the game, strength and conference reads the
stats need), one cohort query, and for `decaying` the current season's game
totals. As-of rankings add the previous season's box-score sums. Results are
cached as before.
