# Ranking scoring engine

`rankings/services/scoring.py` turns a team-by-stat matrix into ranks. It is
pure: no ORM calls, no settings, no I/O. Callers build the matrix from the
warehouse (or a leaderboard query) and the components from a `RankingConfig`.

```python
result = score_teams(
    {team_id: {"yards_per_play": 6.1, "turnover_margin": None}, ...},
    [ScoringComponent("yards_per_play", weight=3), ScoringComponent("turnovers", 1, higher_is_better=False)],
    ScoringOptions(Normalization.ZSCORE, MissingPolicy.EXCLUDE, max_missing_share=0.0),
)
```

## Rules

- **Z-score:** cohort mean and population standard deviation. A stat with no
  spread contributes 0 and adds a warning (returned and logged).
- **Percentile:** 0 to 100, ties get the average rank. A stat with no spread
  scores everyone at 50 and warns.
- **Polarity:** `higher_is_better=False` flips z to `-z` and p to `100 - p`
  before weighting, so higher is always better afterwards.
- **Weights:** stored raw, normalized to sum to 1 by `normalize_weights`
  (returned as `ScoringResult.weights`, so the UI can show both).
- **Missing values:** `MissingPolicy.EXCLUDE` drops a team missing more than
  `max_missing_share` of its components (default 0, so any gap drops it) and
  scores it as average on the gaps below that. `AVERAGE` scores gaps as z = 0 or
  p = 50. `WORST` scores gaps as the lowest normalized value in the cohort. A
  team with no values at all is always dropped. Dropped teams do not shape the
  cohort statistics.
- **Output:** per team, `composite`, `rank` and `contributions` (weighted
  contribution per stat, summing to the composite). Ties share a rank and the
  next rank skips (1, 2, 2, 4). Composites within 1e-9 count as tied.

`RankingConfig` has no `max_missing_share` field yet. Until one is added, callers
use the default of 0.

## Properties tested (Hypothesis)

Ranks do not change when a stat is rescaled by a positive constant or when every
weight is multiplied by one factor, and inverting polarity twice is the identity.
