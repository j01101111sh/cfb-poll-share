# Rankings as of a past week

Choosing an earlier poll week on a ranking page ranks the teams **as of that
week**, so the ranking and the poll describe the same moment. The latest poll
week keeps showing season-to-date stats.

Code: `rankings/services/as_of.py`; wired into `build_results`
(`rankings/services/ranking_results.py`). No migration.

## How it works

Season stats are latest-value snapshots (ADR 0005), so they cannot be
rewound. The as-of ranking is rebuilt from `TeamGameStat` instead:

1. The **cutoff** is the first kickoff of the chosen week
   (`cutoff_for_week`).
2. Each team's stat is the sum of its box-score values for games with
   `start_date` **before** the cutoff. A game at or after it is never read.
3. Derived stats (yards per game, turnover margin) use the same expressions as
   season stats. `team.games` is the number of games counted for the team.
4. The matrix goes through the normal scoring engine.

Week 1 has no earlier games, so nothing is ranked as of week 1; the page says
so. A week with no dated game has no cutoff and is also left empty. Season
stats are never used as a fallback.

## Stats with no game-level source

A stat is available only if every stored stat it needs is mapped in
`stats/services/game_stat_sources.py`. Yards and points **allowed**, for
example, exist only per season. Such stats are listed on the page as not
available for a past week and left out of the score; the remaining weights are
rescaled by the scoring engine. If no component is available, nothing is
ranked.

Exception: conference strength (`team.conference_strength`) is read from game
results with the cutoff applied, so it is available. See
`docs/conference-strength.md`.

## Game filters

A ranking with FBS-only or last-N games (`docs/game-filters.md`) is always built
from this path, even for the latest week, where it has no cutoff and reads every
game played so far.

## Blending last season

A ranking with a prior-season option also blends in last season's box scores
(`docs/prior-season-blend.md`). Its weight comes from the games each team has
played before the cutoff, so nothing at or after the cutoff matters.

## Cache

`ranking-asof:v1:<config_hash>:<season>:<cutoff>:<latest non-status sync run id>`
in the Django cache, 7 days, with no explicit invalidation (the same approach
as `docs/ranking-cache.md`). One extra query finds the cutoff; a miss adds two
aggregate queries over `TeamGameStat`. Page requests never call CFBD.

## Reuse

`build_as_of_matrix(config, season, stat_keys, cutoff)` and `cutoff_for_week`
take a season and a cutoff and know nothing about polls or pages, so the
backtest inputs (E9-06) and the model engine (E8-04) can call them.

## Model integrity

`rankings/tests/test_as_of.py::test_no_lookahead_game_after_cutoff_changes_nothing`
adds games at and after the cutoff with extreme values and checks the result
is unchanged.
