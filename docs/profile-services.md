# Profile query services (E11-01)

Team and player profiles and the head-to-head comparator share three services
in `stats/services/`. None calls CFBD; they read the warehouse only.

| Module | Answers |
| --- | --- |
| `profile_splits.py` | `team_splits`, `player_splits`: venue (home, away, neutral), conference vs non-conference, wins vs losses |
| `profile_trends.py` | `team_trends`, `player_trends`: a weekly series of any stat, per game and season to date |
| `profile_percentile.py` | `stat_percentile`: a season stat's rank and 0 to 100 percentile in a cohort (FBS, conference, position group) |
| `profile_games.py` | The shared game-by-game loader and the rules for reading a stat over several games |

## Rules

- **Games counted:** `game_totals.counted_games(as_of)`: completed, not
  cancelled, scored and kicked off by `as_of` (default now). Pass a pick's lock
  time as `as_of` and no later game can reach a split or a trend.
- **Additive stats** (box-score counts): `total` is the sum, `value` the
  per-game average. A team averages over games that have a value; a player over
  every game with a box-score row, counting an unrecorded stat as 0.
- **Derived team stats** are evaluated once over inputs summed across the games,
  never averaged from per-game ratios (a derived stat's `total` is None).
- **Stats with no game rows** (rates, season-only stats) have no value.
- **Percentile:** same rule as the leaderboard (ties share a rank, strictly worse
  share of the rest, polarity from `StatDefinition.higher_is_better`). The
  subject must belong to the cohort, else the answer is None. No minimum sample
  is applied, so callers should show the sample behind a rate.
- **Cost:** team splits and trends cost 3 queries, player ones 4, and a
  percentile 4, however many games, stats or cohort members.
