# Ranking computation cache

`rankings/services/compute.py` computes a saved `RankingConfig` against the
warehouse and caches the scored result in the Django cache (Redis in
production, local memory in tests).

```python
ranking = compute_ranking(
    config
)  # ComputedRanking(result=ScoringResult, from_cache=...)
```

## Cache key

`ranking:v1:<config_hash>:<season>:<latest sync run id>`

- `config_hash` changes with the season setting, cohort, normalization,
  missing policy and every component's stat, weight and polarity. Title,
  visibility and forks do not change it.
- `season` is the config's season, or the current season when it has none.
- The run id is the newest `SyncRun` for that season. A new sync gives a new
  key, so results recompute on the next request with no explicit invalidation.
  `Kind.STATUS` runs are ignored: game status polling never changes the team
  season stats a ranking reads.

Entries are never deleted. Old keys are not read again and expire after seven
days. Bump `CACHE_KEY_VERSION` if the cached shape changes. A page request makes
one query for the run id; a miss adds one stat query plus the component query.
It never calls CFBD.

See `docs/ranking-as-of.md` for rankings as of a past week.

## Performance

A cold FBS computation with 10 stats and 134 teams is tested to finish in under
1 s (`test_cold_fbs_computation_under_one_second`).
