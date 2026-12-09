# Multi-step rankings

A multi-step ranking is built in stages. Each stage ranks every team on its own,
and later stages combine earlier ones. The classic case is three stages: rank
every team on **offense**, rank every team on **defense**, then **combine** the
two into the final order. Build one at `/rankings/new/stages/` ("New multi-step
ranking" in the gallery); the owner edits it at `/rankings/<slug>/stages/`.

It is an ordinary ranking: permalink, gallery, forks, exports, the poll and
rating comparison columns, as-of-week and "make predictive" all work as for a
weighted ranking. A ranking keeps the kind it was created as.

## Stages

A stage is exactly one of:

| Kind | What it holds | Scored by |
| --- | --- | --- |
| Weighted stats | stats with weights | the normal weighted engine (z-score or percentile, the ranking's *normalization*) |
| Formula | one formula over stats | the formula engine ([formula-rankings.md](formula-rankings.md)) |
| Combine | earlier stages with weights | the combine step below |

Rules, checked when you save (and by `validate_graph` in
`rankings/services/stages.py`):

- Two to six stages; names are required and different from each other.
- A combine stage may read only stages **before** it, so the graph is a DAG by
  construction. A stage that reads itself or a later one is refused, which is how
  cycles are rejected.
- Chains are at most three deep (a weighted or formula stage is depth 1; a
  combine stage is one deeper than its deepest input).
- Every stage but the last must feed a later stage, and the **last stage must be a
  combine stage**: it is the ranking.

## What passes between stages

Chosen per ranking as *Passed between stages*:

- **Normalized score (default).** Each input stage's composite is standardized to
  a z-score across the teams that stage scored, then the combine stage takes the
  weighted mean (weights are shares of the total). We default to it because it
  keeps how far apart teams are: a big gap in offense counts for more than a
  narrow one. Every stage is standardized exactly once, whatever it computed, so
  a formula stage, a z-scored weighted stage and a percentile stage land on one
  scale and nothing is scaled twice.
- **Rank.** Each input hands over its ranks and `combine()` (the consensus step in
  `rankings/services/combine.py`) takes the weighted mean rank. Ranks ignore the
  size of the gaps, which is the point if one stage has outliers. The composite
  shown is how many places above the bottom of the longest list the average rank
  sits, so higher is still better.

## Missing values

A team a combine stage cannot read from every input follows the ranking's
*missing values* setting:

| Setting | Score mode | Rank mode |
| --- | --- | --- |
| Leave the team out | dropped, counted as left out | dropped |
| Score it as average | that input counts as 0 (the mean z-score) | ranked just below that stage's list |
| Score it as the worst | that input counts as the stage's lowest z-score | ranked just below that stage's list |

A team that was filled in is marked with an asterisk in the preview.

## Opponent-neutral stats

Season stats are raw numbers: an offense that played weak defenses looks the same
as one that played strong ones. Raw stats stay allowed, but the builder, the
preview and the results page warn for every weighted or formula stage that reads
none of strength of schedule, strength of record, SP+ or conference strength
(`OPPONENT_ADJUSTED_KEYS` in `stages.py`). Add one of those to the stage, or
accept the warning.

## Results, caching and as-of

- The results page shows the final order, a column for each input of the last
  stage, and a "Stage by stage" section with every stage's top five.
- Stage output is part of the ranking's cached result (`ScoringResult.stages`),
  so it shares the cache key of the ranking (`config_hash`, season, latest sync
  run). The hash covers the pass mode, stage order, names, formulas, terms and
  weights.
- **As of a past week**: like a formula, the graph needs every stat any stage
  reads to have a box-score source. If one does not, nothing is scored and the
  stats are listed as unavailable; a stage cannot silently drop a stat.
- All stages read one team-by-stat matrix, so the queries are the same as for a
  weighted ranking over the same stats.

## Predictive models

Making a multi-step ranking predictive freezes the **whole graph by value** in the
model's `config_snapshot` (`stages`, `stage_pass`, `stage_normalization`), with
each stat's polarity at that time. A locked model never changes; editing the
ranking afterwards leaves the model alone, and the owner forks a new version.

At each cutoff the graph is scored from games that kicked off **before** the
cutoff, and the final composite is standardized (a z-score) so the margin
parameters of ADR 0006 apply. Nothing after kickoff reaches a stage:
`predictions/tests/test_staged_model.py` changes later games and checks that
scores and picks do not move. Snapshot `normalization` is always `zscore`; the
ranking's own normalization for weighted stages is kept as `stage_normalization`.
Weighted rankings carry none of these keys, so their snapshots and hashes are
unchanged.

## Data and quota

`RankingStage` and `StageTerm` (migration `rankings/0008_multi_step_rankings`),
plus `RankingConfig.stage_pass` and the `staged` mode. A term names either a stat
or an earlier stage (a database check keeps it to exactly one). Nothing calls
CFBD, so the quota impact is none.
