# Formula rankings

A formula ranking scores every team with an algebraic formula over stats, such as
`(points_per_game - points_allowed_per_game) + 0.5 * strength_of_schedule`, and
ranks teams by the result, highest first. It is an ordinary ranking: ownership,
visibility, permalinks, forks, exports, as-of-week and the results page work as
for a weighted ranking. Build one at `/rankings/new/formula/`; edit it at
`/rankings/<slug>/formula/` (owner only). A ranking keeps the kind it was
created as.

## The language

Numbers, stats, `+ - * /`, brackets, unary minus, and these functions: `abs(x)`,
`sqrt(x)`, `log(x)` (natural log), `min(a, b, ...)`, `max(a, b, ...)`.

- A stat is its key, `team.points_per_game`. A name with no dot is short for
  `team.<name>`.
- Only active team stats a ranking may use are accepted (the same list as the
  weighted builder). An unknown name suggests the closest keys.
- There is no `eval`. `rankings/services/formula.py` is a small recursive-descent
  parser that builds an expression tree; anything outside the grammar is an
  error with the character it starts at.
- Limits: 500 characters, 100 nodes, 20 levels of nesting, 15 different stats.

Higher scores rank higher. There is no normalization or weighting: write
`-team.points_allowed_per_game` for a stat where lower is better.

## Where it is evaluated, and missing values

**Python over the matrix the ranking already loads**, not SQL. A ranking reads
one team-by-stat matrix for its cohort (stored stats, derived stats such as yards
per game, game totals) and the formula is evaluated per team on those values. A
formula therefore costs the same queries as a weighted ranking with the same
stats (a test checks the count does not grow with the number of teams). The same
evaluation serves the as-of-week path, which sums box scores and cannot be a
single SQL expression. Derived ratio stats are still SQL expressions on the
leaderboards (the earlier decision); a formula may read them as inputs.

A team has **no score** when a stat the formula reads is missing, a divisor is
zero, `log` gets a number that is not above zero, `sqrt` gets a negative number,
or the result is not finite. The ranking's *missing values* setting then applies
to the formula's value: leave the team out, score it as the mean of the scored
teams, or as the lowest.

## Hash, as-of and prediction

- `config_hash` includes the **canonical** formula (full stat keys, explicit
  brackets, one spelling per number), so spacing, short names and `1` versus
  `1.0` do not change it. Weighted rankings do not carry the key, so their hashes
  are unchanged.
- As of a past week, a formula needs *every* stat it reads to have a box-score
  source. If one does not, nothing is scored and the stat is listed as
  unavailable (a formula cannot drop a term and keep its meaning).
- **Predictive models** freeze the canonical formula in `config_snapshot`
  (`formula`, with `components` empty and `normalization` `zscore`). At each
  cutoff the formula's value is standardized across the teams scored with games
  before the cutoff (a z-score), then the margin parameters of ADR 0006 apply as
  for a z-score composite: `margin = k * (home z - away z) + HFA`, default
  k = 10. The raw value is stored beside the score. No spread, or one team, gives
  every team z = 0. A locked model never changes; edits fork a new version.

## For later work

`parse_formula`, `evaluate` and `score_formula` are pure and take any mapping of
names to values, so multi-step rankings ([multi-step-rankings.md](multi-step-rankings.md)) can use a formula as a stage, and later work can use stage outputs as
variables and prior-season blends (#410) can use week or games counts.
