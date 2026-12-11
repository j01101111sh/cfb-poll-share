# Weighting recent games

A weighted, formula or multi-step ranking can count recent games of the
**current season** more than early ones. The option is off by default; every
existing ranking is unchanged.

Code: `rankings/services/as_of.py` (`recency_weight`, `games_played_by_team`),
`score_recency_config` in `rankings/services/compute.py`.
Migration: `rankings/0011_recency_weighting` (one nullable column on
`RankingConfig`). No CFBD calls.

## The option

`recency_half_life_weeks` (1 to 20, blank = off). A game's weight is
`0.5 ** (weeks before the ranking date / half-life)`, so a game played one
half-life before the date counts half as much as one played on that date.
The ranking date is the cutoff of an as-of ranking; for the season-to-date
ranking it is the latest kickoff, so the newest game has full weight.

## How it is applied

Box scores are summed with each game's weight, and `team.games` becomes the sum
of the weights. Per-game and ratio stats are then worked out from the weighted
totals, so yards per game is a weighted average of the games. A total such as
total yards is weighted too, so prefer per-game stats.

Stat totals are latest-value snapshots (ADR 0005) and cannot be weighted per
game. A recency-weighted ranking is therefore always built from game-level
stats, also on the season-to-date page, exactly like a ranking with a game
filter (`docs/game-filters.md`, `RankingConfig.needs_game_level`). A stat with no game-level source is
unavailable, as for any past week (`docs/ranking-as-of.md`); in the
season-to-date view a ranking with no usable stat shows an error. Stats that
are not box-score sums (strength of schedule, strength of record, conference
strength) are not weighted.

## Game filters

Recency combines with FBS-only and last N: the filters pick the games, then each
picked game is weighed by its age. With last-N reach-back, games from last season
are weighed by age too, so they count little unless the half-life is long.

## Prior season

Recency applies to the current season only. The prior-season blend
(`docs/prior-season-blend.md`) still adds last season's games unweighted by
age, scaled by the prior weight. A fading prior weight follows the **real**
number of games played, not the weighted count.

## Hash, models and forks

The half-life is in `config_hash` only when set. It is frozen into a predictive
model's snapshot (`recency_half_life_weeks`, only when set) and read back at
every cutoff; an edit forks a new version. A fork copies it.

## No lookahead

Only games with `start_date` strictly before the cutoff are read, and weights
depend on the cutoff, never on later games.
`rankings/tests/test_recency_weighting.py::test_no_lookahead_game_after_cutoff_changes_nothing`
checks it.
