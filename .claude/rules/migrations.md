---
paths:
  - "**/migrations/**"
  - "**/models/**"
---

# Migrations

- Migrations must be idempotent and append-only from the first production install (see `docs/migrations.md`).
- Never hand-edit a generated migration except for the cases explicitly listed in `docs/migrations.md`.
- Two open PRs must not add the same migration number: check `main` and other open PRs before adding a migration. The PR that merges second renumbers and rebases.
- Never leave two leaf migrations in an app.
- Verify with `uv run python manage.py makemigrations --check --dry-run` (included in `scripts/check.sh`).
