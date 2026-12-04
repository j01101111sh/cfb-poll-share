# Ranking templates

Starter recipes give a new user a working ranking in one click (E7-05).

- **Where they live.** `rankings/data/ranking_templates.json`, versioned in git
  and validated on load (`rankings/services/ranking_templates.py`). Each entry
  has a `key`, `title`, `description` and weighted `components`. Every stat must
  be an active team stat in `stats/data/stat_definitions.json`; weights are
  positive strings with at most 4 decimals. Bump `version` if the shape changes.
- **No seeding.** Templates are not database rows, so there is nothing to seed
  and re-running a deploy cannot duplicate or alter anything. No migration.
- **Start from template.** `create_from_template(owner, key, title=None)` makes
  an ordinary `RankingConfig` plus components (default options, link-only, no
  `forked_from`). The copy never refers to the file, so editing or removing a
  template later cannot change a copy that exists.
- **Needs seeded stats.** The copy points at `StatDefinition` rows; if the
  startup seed has not run, `MissingStatDefinitionsError` is raised and nothing
  is created.
- **Shipped.** Balanced efficiency, Offense first, Defense first, all built from
  PPA, success rate and explosiveness, which are stored (not derived) stats.

The builder UI (E7-04) will list `load_templates()` and call
`create_from_template`.
