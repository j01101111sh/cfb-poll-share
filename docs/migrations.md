# Migrations

## Policy

Migrations are **append-only from the first production release**. After that
release, never delete, renumber, squash or edit a migration that has shipped.
Add a new one on top instead.

Before the first production release there is no production data, so the
history has been squashed twice: first in E5-18 (#268) and again after 0.1.0,
when every app (`accounts`, `core`, `forum`, `predictions`, `rankings`,
`stats`) was reset to a single fresh `0001_initial` with an identical schema.
The only hand edits to the generated files are:

- `accounts/0001_initial` keeps `run_before = [("core", "0001_initial")]`, so the
  user table is the first project table created.
- `stats/0001_initial` starts with `TrigramExtension()`, which the trigram
  search indexes need.
- `predictions/0001_initial` ends with three `RunSQL` operations (copied from
  the old history) that create the database triggers guarding locked models,
  the model audit log and locked brackets.

`StatDefinition` rows are not created by a migration. The `seed_stat_definitions`
startup hook creates them and is safe to re-run.

## Resetting a dev database after the squash

Existing dev databases, and any database created by 0.1.0, hold the old
migration history and will not migrate. Drop the volumes and start again:

```
docker compose -f compose.yaml -f compose.dev.yaml down -v
docker compose -f compose.yaml -f compose.dev.yaml up
```

If you run Postgres yourself, drop and recreate the database instead, then run
`uv run python manage.py migrate`.

In a Codespace or dev container, run `cfbresetdb` instead. It drops and recreates
the database, migrates and runs the startup hooks.
