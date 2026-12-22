# Recipe export and import

A ranking's recipe can be downloaded as a JSON file and imported on this or
another instance (#599). Use it to move a recipe between instances, to post one
in the forum, or to keep your own set of starting points.

## Download

On a ranking's page, **Download recipe** saves `<title>.recipe.json`
(`/r/<slug>/recipe/`). Anyone who can open the ranking can download it. The file
holds the title, the options and the stats, formula, rules or stages. It holds
no owner, slug, visibility, results or fork link.

Four kinds have a recipe: weighted, formula, game points and multi-step.
Hand-ordered, consensus and human-adjusted rankings are opinions about one week
or about other rankings, so they have none and the link is not shown.

## Import

**Import a recipe** (on the Rankings page and on the new-ranking page) takes an
uploaded file or pasted text. A valid recipe becomes a new ranking owned by the
importer, link-only, with no `forked_from`. Nothing is saved unless the whole
recipe is valid, and every problem is listed at once. Importing needs a signed-in
member; a kind whose feature toggle is off cannot be imported.

Checks, all strict:

- At most 64 KB, valid UTF-8 JSON, no `NaN`.
- `format` must be `cfb-poll-share.ranking-recipe` and `version` must be `1`.
- Every field must be known. An unknown option or key is an error, not ignored.
- Every stat must exist on this instance (game-points rules need a stat the
  box-score sync stores). An unknown stat is named, never dropped.
- Options, weights, rules and stage graphs go through the same forms and parsers
  as the builders, so the limits are the builders' limits.
- Formulas go through the safe parser (`rankings/services/formula.py`). Nothing
  in a recipe is ever executed.
- A `season` is a year this instance has; a `conference` is found by name.

## Format

```json
{
  "format": "cfb-poll-share.ranking-recipe",
  "version": 1,
  "kind": "weighted",
  "title": "Balanced efficiency",
  "options": {"cohort": "fbs", "normalization": "zscore", "season": null},
  "components": [{"stat": "team.off_ppa", "weight": "1"}]
}
```

`kind` is `weighted`, `formula`, `points` or `stages`. The body key follows it:

| kind | body | options |
|---|---|---|
| `weighted` | `components`: `{stat, weight}` | scope, `normalization`, `missing_policy`, prior-season and recency options, game filters |
| `formula` | `formula`: text | scope, `missing_policy`, prior-season and recency options, game filters |
| `points` | `rules`: `{kind, points, stat?, comparison?, threshold?, margin_min?, margin_max?, tier?, conditions?}` (a named conference is written by name) | scope, `aggregation` |
| `stages` | `stages`: `{name, kind, formula?, terms?}`; a term is `{stat, weight}` or, in a `combine` stage, `{stage, weight}` naming an earlier stage | scope, `normalization`, `missing_policy`, `stage_pass` |

Scope is `season` (a year, or `null` for the current season), `cohort` and
`conference`. A left-out option takes the builder's default. Weights and points
are strings so they stay exact.

## Version policy

`version` changes only when a reader of the old version could misread a new file.
A newer version is refused with a message rather than guessed at. Adding an
optional field later needs no bump, and an older reader will refuse the unknown
field, which is intended.

## Not built

Saving a recipe as a personal template (the issue's optional item) is not part of
this change; a downloaded file is the personal template for now.
