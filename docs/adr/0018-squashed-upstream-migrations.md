# 0018. One squashed migration per app, upstream apps included

- Status: Accepted
- Date: 2026-12-30
- Issue: #895
- Deciders: `j01101111sh`

## Context

A fresh database ran 48 migrations, 39 of them from Django's apps and
`django-tasks-db`. Every test run, CI job and new install pays for them. There
are no production installs, so history can be rewritten.

## Options considered

### Squash only the project's apps

- Pro: nothing upstream to maintain.
- Con: leaves 39 of the migrations.

### Override upstream apps with `MIGRATION_MODULES`

- Pro: one migration per app, 11 in all.
- Con: upstream migrations added by an upgrade are ignored until we fold them in.

## Decision

Override `admin`, `auth`, `contenttypes` and `django_tasks_database` with
project-owned packages under `core/upstream_migrations/`, each holding one
`0001_initial` generated from the installed version.

## Consequences

A Django or `django-tasks-db` upgrade that adds a migration fails a test until
someone folds it in ([docs/migrations.md](../migrations.md)). Databases created
before this change must be reset. A new third-party app with more than one
migration needs the same treatment.

## Validation

`pg_dump --schema-only` before and after matches apart from column order, and
the content types and permissions are the same.
`core/tests/test_upstream_migrations.py` guards the upstream list.
