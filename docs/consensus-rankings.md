# Consensus rankings

A consensus ranking merges two or more **sources** for one week into one top 25:
the polls (AP, Coaches, CFP), rankings you may open (formula, hand-ordered or
human-adjusted) and computer ratings (SP+, FPI, SRS, Elo). Create one at
`/rankings/new/consensus/` ("New consensus ranking" in the gallery). The owner
edits it at `/rankings/<slug>/combine/`.

It is an ordinary ranking: permalink, gallery, forks, exports and the poll and
rating comparison columns work as for a hand-ordered ranking. Each team's note
says its score and how many sources listed it.

## How sources are combined

Each source gets a weight (default 1). Every method turns a source's rank into
points and takes the weighted mean, so adding sources does not change the scale.

| Method | Points for a rank | Better is |
| --- | --- | --- |
| Average rank (default) | the rank itself | lower |
| Borda points | `26 - rank` (25 for first, 1 for 25th, 0 below) | higher |
| Average of normalized scores | `(size - rank + 1) / size`, `size` = teams the source ranks | higher |

**Ties** break by more sources listing the team, then its best single rank, then
its name, so the order is always strict.

**Teams a source does not list.** Polls list 25 teams, ratings and formula
rankings list many more, so the rule matters. The page shows it as "A team a
source does not list":

- `placeholder` (default): the team counts as ranked just below that source's
  list (rank `size + 1`, and 0 Borda or normalized points).
- `listed_only`: the team is scored only over the sources that list it. A team
  one source loves and the rest ignore can rise high, so use it with care.

Only the top 25 of the merged order is kept.

## Snapshot, not live

The order is worked out when the owner saves, and again when they press
**Recompute from saved sources**. Later changes to a source (a new poll week, an
edited ranking) do not move it. That keeps a shared link stable, and a source can
be edited or deleted without surprises (a deleted ranking source stays listed by
title and is skipped on recompute). The recipe is on the ranking's page.

Like hand-ordered and adjusted rankings, a consensus ranking **cannot be made
predictive**, so the model-integrity (no lookahead) rules do not apply: it is
never graded, and a source can legitimately be a poll released after kickoff.
Sources used for a week come from that week's stored polls, the ratings snapshot
in force at that week, and rankings computed for that week.

## Who may combine what

- A member may combine only rankings they may open (not ones hidden by staff,
  unless they own them). The picker offers shared rankings and the member's own.
- The result inherits the most restrictive visibility of its sources unless the
  owner owns them: using someone else's `link_only` ranking forces `link_only`.
  Polls and ratings are instance data and never restrict.
- Only the owner may edit or recompute. Staff and other members get 403, and
  anonymous visitors are sent to sign in.
- A fork copies the recipe and the stored order, starts `link_only`, and its
  owner must still be able to open every source to recompute it.

## Sharing and CFBD terms

Polls and ratings are CFBD data kept for private use. The combined order is a
derived ranking, but there is no bulk export of the underlying poll or rating
data: exports contain the combined order and the usual poll columns, and
computer ratings are never included in exports.

## Reusing the combine step

`rankings/services/combine.py` is a pure function (`combine(sources, method,
rule, names, limit)`) with no database access. Multi-step rankings
([multi-step-rankings.md](multi-step-rankings.md)) call it for each combine stage that passes ranks. `rankings/services/consensus.py` loads the
sources, enforces access and stores the result.

## Data and quota

`ConsensusSource` rows (migration `rankings/0005_consensus_rankings`), plus
`RankingConfig.combine_method` and `unranked_rule`. Nothing calls CFBD, so the
quota impact is none.
