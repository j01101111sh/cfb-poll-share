# Guide to ranking and model options

This page is the map. It says what each kind of ranking is for, what each option
does, when to reach for it, and which options work together. Each section links to
the page with the details, so the rules are written down once, there.

## Choosing a kind of ranking

A ranking keeps the kind it was created as. To change approach, make a new ranking
or fork one.

| Kind | Start here | Use it when | Predictive? |
| --- | --- | --- | --- |
| **Weighted** | `/rankings/new/` | You want to say "offense matters three times as much as turnovers." The usual starting point. See [ranking-builder.md](ranking-builder.md), [scoring.md](scoring.md), [ranking-templates.md](ranking-templates.md). | Yes |
| **Formula** | `/rankings/new/formula/` | The weights are not enough and you want to write the arithmetic yourself, such as `(points_per_game - points_allowed_per_game) + 0.5 * strength_of_schedule`. See [formula-rankings.md](formula-rankings.md). | Yes |
| **Game points** | `/rankings/new/points/` | You care about what happens in each game ("3 points for a win, 1 for 400 yards, -2 for a turnover") rather than season totals. See [game-points-rankings.md](game-points-rankings.md). | Yes |
| **Multi-step** | `/rankings/new/stages/` | You want to rank offense and defense separately and then combine them, or otherwise build the order in two to six stages. See [multi-step-rankings.md](multi-step-rankings.md). | Yes |
| **Consensus** | `/rankings/new/consensus/` | You want to merge polls, computer ratings and other rankings into one top 25. See [consensus-rankings.md](consensus-rankings.md). | No |
| **Hand-ordered** | `/rankings/new/manual/` | You want to order up to 25 teams yourself for one week. See [manual-rankings.md](manual-rankings.md). | No |
| **Human-assisted (adjust)** | "Adjust by hand" on any ranking | You trust a computed order mostly, but want to move, pin or annotate a few teams. See [adjusted-rankings.md](adjusted-rankings.md). | No |
| **BCS-style comparison** | `/rankings/bcs/` | You want to see how the old BCS shape (polls plus computers) would rank a week, beside your own ranking. It is a read-only page, not a ranking you save. See [bcs-comparison.md](bcs-comparison.md). | No |

A short way to pick:

- Start with **weighted**. Move to a **formula** when you hit its limits.
- Use **game points** when the question is "who wins games convincingly" and a
  season total hides it.
- Use **multi-step** when you want two ideas (offense and defense, or a formula
  and a rating) kept apart until the end.
- Use **consensus** when you do not have an opinion of your own, only sources you
  trust. Use **hand-ordered** or **adjust** when you do.

Hand-ordered, adjusted and consensus rankings are people's opinions, or merges of
them, written down for a week. They are never graded as models, because nothing
proves the author ignored results that came after the week (see
[Predictive models](#predictive-models-and-locking)). They also do not use any of
the stat options below.

## Options that shape the numbers

These change which games and seasons feed the stats. All are off by default, and a
ranking without them is exactly as it was before they existed.

### Normalization

Z-score (default) or percentile. Z-scores keep how far apart teams are; a big gap
counts for more than a small one. Percentiles ignore the gaps, which helps when a
few teams are outliers. Weighted rankings choose it directly
([scoring.md](scoring.md)); in a multi-step ranking it applies to the weighted
stages, and stages are standardized again where they meet
([multi-step-rankings.md](multi-step-rankings.md)).

### Missing-stat policy

What to do with a team that has no value for a stat: **leave it out** (default),
**score it as average**, or **score it as the worst**. Leaving teams out is honest
but can shorten the list; the other two keep every team in. The setting also
applies to a formula's value, to a combine stage in a multi-step ranking, and to
teams that a prior-season blend has no last-season value for. Game-points rankings
have no such setting: a stat rule simply earns nothing in a game with no value.
Consensus rankings have their own rule for teams a source does not list
([consensus-rankings.md](consensus-rankings.md)).

### As-of week

Choose an earlier poll week on any ranking page and the ranking is rebuilt from
games that kicked off **before that week's first kickoff**, so it can sit beside the
poll from the same moment. The latest week shows season to date. A stat with no
game-level source (yards allowed, for example) is left out of a weighted ranking
for a past week, and stops a formula or multi-step ranking from scoring at all. See
[ranking-as-of.md](ranking-as-of.md). Hand-ordered rankings are pinned to their own
week, and consensus rankings are a snapshot of the week they were built for.

### FBS-only

Count only games against FBS opponents (by the opponent's division that season).
Use it to keep FCS games from padding a team's numbers. Combine it freely with the
other options. See [game-filters.md](game-filters.md).

### Last N games, with optional reach-back

Use only each team's newest N games, to measure current form. By default a team
with fewer than N games uses what it has; **reach-back** fills the gap from last
season's newest games, so at week 1 every team is ranked on last season's final N.
It cannot be combined with the prior-season blend (the same game would count
twice). See [game-filters.md](game-filters.md).

### Prior-season blend

Mix the previous season into this one so early-season rankings are not noise, with
a weight that is fixed, or fades as games are played. It blends the underlying
totals, never two averages, and teams with no last-season data fall under the
missing-stat policy. See [prior-season-blend.md](prior-season-blend.md).

### Recency weighting

Count recent games of the current season more than early ones, using a half-life
in weeks. Use it when you believe form matters more than the full-season record.
See [recency-weighting.md](recency-weighting.md).

### Opponent adjustment

There is no switch for it. Raw season stats ignore who was played, so add strength
of schedule, strength of record, SP+ or conference strength as a stat. Multi-step
rankings warn when a stage reads none of these. See
[multi-step-rankings.md](multi-step-rankings.md) and
[conference-strength.md](conference-strength.md).

## Which options work with which kinds

| Option | Weighted | Formula | Multi-step | Game points | Consensus, hand-ordered, adjust |
| --- | --- | --- | --- | --- | --- |
| Normalization | yes | not used | on weighted stages | not used | no |
| Missing-stat policy | yes | yes | yes | no (rules earn nothing) | no (consensus has its own rule) |
| As-of week | yes | yes | yes | yes | fixed to their own week |
| FBS-only, last N | in the builder | in the builder | not in the stage builder | no | no |
| Prior-season blend | in the builder | in the builder | not in the stage builder | no | no |
| Recency weighting | in the builder | in the builder | not in the stage builder | no | no |

Where options meet:

| Combination | Result |
| --- | --- |
| Last N and prior-season blend | **Refused.** Both pull in last season's games, so a game would count twice. The ranking form and the model reject it. |
| FBS-only and prior-season blend | Allowed. The filter applies to both seasons' games. |
| FBS-only, last N and recency | Allowed. The filters pick the games, then each is weighed by its age. |
| Recency and prior-season blend | Allowed. Recency covers this season only; last season comes in unweighted by age, scaled by the prior weight. |
| Any filter, recency or blend, plus a stat with no game-level source | The stat is unavailable and listed. A weighted ranking drops it and rescales the other weights; a formula or multi-step ranking is not scored. |
| Game filter or recency, plus conference strength | Conference strength is unavailable (it needs every game of a conference). |
| Game points with any stat option | Not offered; the form refuses them. |

A ranking that uses a game filter or recency is built from game box scores even
for the latest week, so the page says "Ranked season to date from game box scores."

## Predictive models and locking

A weighted, formula, game-points or multi-step ranking can be made **predictive**:
a frozen copy of the recipe that picks every game after it was created, locks before
kickoff, and is graded against Vegas and the polls. Only the ranking's **owner** can
do this. Use "Make predictive model" on the ranking's page. See
[predictive-models.md](predictive-models.md), [picks.md](picks.md) and
[lock-sweep.md](lock-sweep.md).

- **Everything above is frozen with the model**: the stats, formula, rules or stages,
  and the filter, blend and recency options. Editing the ranking later never
  changes a model; a locked model never changes, and an edit forks a new version.
- **No lookahead.** At every pick only games before that game's cutoff are read.
  That is why hand-ordered, adjusted and consensus rankings cannot be made
  predictive: their order cannot be shown to ignore later results.
- To see how a recipe would have done in past seasons without making forward
  claims, use [backtests.md](backtests.md), [season-replay.md](season-replay.md) or
  the single-week simulation below.
- Results: [model-scorecard.md](model-scorecard.md),
  [predictive-leaderboard.md](predictive-leaderboard.md).

### Simulate as of a past week

The model's owner can freeze a model at a past week (week 2 or later) and see
every later regular-season game estimated from that one rating, beside how the
games finished. Use it to ask "how good would this model have been from that
point on?" without making a forward claim. It is **not a tracked pick**: it writes
no pick or grade, never touches the scorecard, leaderboard or lock state, and is
labelled "Simulation, not a tracked pick". Ratings use only games before the week,
and `k` and sigma are fitted on earlier seasons only. The model's game filter and
recency weighting apply. Start it from the Activity tab of the model's page or with
`manage.py simulate_model`. See [simulation.md](simulation.md); for a rolling
week-by-week version see [backtests.md](backtests.md).

### Rest-of-season projection (Monte Carlo)

The Picks tab of a model's page links to a projection that plays the rest of the season 5,000 times
from the model's own ratings and reports expected wins, bowl eligibility, an
undefeated season and the conference race for every FBS team. Use it to ask "where
is this season heading?" rather than "who wins Saturday?". It is **not a pick**: it
never locks the model, is never graded and does not enter any leaderboard, and
ratings do not move during the simulated season. Only the owner recomputes it.
See [season-projection.md](season-projection.md) and the decision in
[ADR 0012](adr/0012-provisional-probabilities-in-season-projections.md).

### Feedback on a model

Signed-in members can comment on a model's page, on its Activity tab. Comments sit beside the model and
never feed a pick, so they do not affect locking or the no-lookahead rule. See
[model-comments.md](model-comments.md).

## Who can do what

Anyone signed in can build rankings and open shared ones. Only the owner edits a
ranking, adjusts it, or makes it predictive; to build on someone else's, fork it
first. See [ranking-access.md](ranking-access.md) and
[ranking-permalinks.md](ranking-permalinks.md).

## Related pages

- Compare against the polls and ratings on any ranking's results page, or merge
  them with a [consensus ranking](consensus-rankings.md).
- Set two rankings side by side, with rank correlation, the biggest gaps and a
  week-by-week trajectory: [ranking-compare.md](ranking-compare.md).
- Share a result: [exports.md](exports.md).
- Playoff brackets from a model: [playoff-brackets.md](playoff-brackets.md).
