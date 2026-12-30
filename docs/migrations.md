# Migrations

## Policy

Migrations are **append-only from the first production install**. From then on,
never delete, renumber, squash or edit a migration that has shipped. Add a new
one on top instead.

0.1.0 is published, but the project assumes nobody runs it in production, so
there is still no data to carry over. Publishing a later release does not by
itself start the policy. Recording the first production install here does.

Until then the history has been squashed three times: in E5-18 (#268), after
0.1.0 (#787) and in #895. Each app, including Django's and the task queue's,
now has a single `0001_initial`, so a fresh database runs one migration per app.
The hand edits to the generated files are:

- `accounts/0001_initial` keeps `run_before = [("core", "0001_initial")]`, so the
  user table is the first project table created.
- `stats/0001_initial` starts with `TrigramExtension()`, which the trigram
  search indexes need.
- `predictions/0001_initial` ends with three `RunSQL` operations (copied from
  the old history) that create the database triggers guarding locked models,
  the model audit log and locked brackets.

`StatDefinition` rows are not created by a migration. The `seed_stat_definitions`
startup hook creates them and is safe to re-run.

## Django and task queue migrations

`MIGRATION_MODULES` (in `config/settings/base.py`) points `admin`, `auth`,
`contenttypes` and `django_tasks_database` (the label of `django-tasks-db`) at
packages under `core/upstream_migrations/`. Django ignores the migrations those
packages ship, so an upgrade that changes their models changes nothing until we
fold it in. `sessions` ships one migration and is used as is. See
[ADR 0018](adr/0018-squashed-upstream-migrations.md).

`core/tests/test_upstream_migrations.py` fails when an installed package ships a
migration that is not listed in `FOLDED`. When it does:

1. Read the new upstream migration. Note any `RunPython`, `RunSQL` or database
   extension, which a generated file would miss.
2. If it changes the schema or model state, keep `0001_initial` and run
   `uv run python manage.py makemigrations <label>`, which writes a `0002` into
   our package. Copy in by hand whatever step 1 found that existing rows need.
   The next squash, if there is one, folds it into `0001_initial`. Do not delete
   `0001_initial` to regenerate it: other apps depend on it.
3. Add the upstream name to `FOLDED` in that package's `__init__.py`.
4. Run `uv run python manage.py makemigrations --check --dry-run` and `migrate`
   on an empty database.

## Resetting a database after a squash

A database created by 0.1.0, or by an older `main`, must be reset. Django
matches migrations by name, so it would treat the new `0001_initial` files as
already applied and leave the schema incomplete. The one exception is a database
fully migrated on `main` just before #895, which already has the same schema.
If in doubt, reset. Drop the volumes and start again:

```
docker compose -f compose.yaml -f compose.dev.yaml down -v
docker compose -f compose.yaml -f compose.dev.yaml up
```

If you run Postgres yourself, drop and recreate the database instead, then run
`uv run python manage.py migrate`.

In a Codespace or dev container, run `cfbresetdb` instead. It drops and recreates
the database, migrates and runs the startup hooks.
