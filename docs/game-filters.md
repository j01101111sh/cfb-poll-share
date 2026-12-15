# Game filters: FBS-only and last N games

A ranking can limit which games feed its stats, to strip FCS padding or to
measure recent form. Both options are off by default; existing rankings are
unchanged.

Code: `rankings/services/game_filter.py` (the setting and the window rule),
loaded by `build_as_of_matrix` in `rankings/services/as_of.py`. Migration:
`rankings/0010_game_filters` (three columns on `RankingConfig`). No CFBD calls:
it reads the box scores already in the warehouse.

## The options

| Field | Meaning |
| --- | --- |
| `fbs_opponents_only` | Count only games whose **opponent** was an FBS team in that game's season. |
| `last_n_games` | Use only each team's newest N games, by kickoff. Blank means every game. |
| `last_n_reach_back` | A team with fewer than N games this season also takes its newest games from the previous season to make up N. Off by default. |

The window is applied **after** the FBS filter: "last 6, FBS only" is the last
six games against FBS opponents. A game with no kickoff time cannot be placed in
order, so a last-N window leaves it out. Bowls and playoff games are ordinary
games ordered by kickoff, so they are in a team's last N when they are among the
newest.

## Last N and the previous season

By default last N uses the **current season only**, and a team with fewer than N
games uses all it has (so its per-game stats rest on fewer games). With
`last_n_reach_back` the shortfall is filled from the previous season's newest
games, so every team's window holds N games once enough have been played. At
week 1 nothing has been played this season, so every team is ranked on last
season's final N games. Last season's games are read for the teams in this
season's cohort, whatever their division was last year, and with FBS-only they
are filtered by the opponent's division **in that season**.

### How this differs from the prior-season blend

`docs/prior-season-blend.md` is a separate mechanism: it mixes the **whole**
previous season into the totals with a weight (fixed or fading), then works out
rates from the blended totals. Last N with reach-back swaps old games into a
fixed-size window instead, with full weight and no fade.

The two **cannot be combined**: both pull in last season's games, so using both
would count a game twice. The builder and the model refuse a ranking with a
last-N window and a prior-year mode. FBS-only does combine with the blend: the
filter applies to both seasons' games.

## Where it applies

- **Weighted, formula and multi-step rankings.** Game-points, hand-ordered and
  consensus rankings do not use these options (they are refused on save).
  The builder offers them for weighted and formula rankings; multi-step rankings
  carry them on the model, not the stage builder.
- **Season to date too.** Season stats are latest-value snapshots (ADR 0005)
  and cannot be filtered by game, so a ranking with a filter is built from
  `TeamGameStat` even for the latest week, as `compute_ranking_as_of(config, None)`
  (no cutoff: every game played so far). The page says "Ranked season to date from
  game box scores" and adds a sentence naming the filters.
- **Past weeks** use the same path with the week's cutoff, as in
  `docs/ranking-as-of.md`.

## Stats left out

A stat needs a game-level source (`stats/services/game_stat_sources.py`, or the
per-game efficiency counts of `docs/game-efficiency.md` once those are loaded:
PPA, success rate, explosiveness and havoc). Without either, the stat has none
(yards and points allowed, for example) and is listed on the
ranking and left out of the score, and the other weights are rescaled. A
formula or multi-step ranking needs every stat it reads, so it is not scored at
all if one is unavailable. **Conference strength is also unavailable** with a
filter: it is worked out from every game of a conference's teams and cannot
follow a per-team window. The builder preview shows the same list.

## No lookahead

Only games with `start_date` strictly before the cutoff are read, for the
window and for reach-back alike, so a game at or after the cutoff changes
nothing. Reach-back games are from an earlier season and also checked against
the cutoff. Tests:
`rankings/tests/test_game_filters.py::test_no_lookahead_games_at_or_after_the_cutoff_change_nothing`
and
`predictions/tests/test_game_filter_model.py::test_no_lookahead_later_games_do_not_change_window_scores`.

## Hash, cache and models

- The filters are part of `config_hash` only when on (`games`: FBS flag, N and,
  with an N, the reach-back flag), so every other ranking keeps its hash.
- The as-of cache key has no cutoff part for a season-to-date result
  (`to-date`) and is otherwise as in `docs/ranking-as-of.md`.
- **Predictive models** (`model-integrity`): the filters are copied into the
  frozen snapshot as `game_filter` (only when on) and read back at every pick's
  cutoff, so they cannot change after locking; an edit forks a new version.
- A fork copies the filters. Only the owner may edit them.

## Cost

A filtered ranking runs the same aggregate queries as a past-week ranking. A
last-N window adds one query for each team's game list (and one more for last
season with reach-back) and one for the box-score rows of the chosen games.
Results are cached as before.
