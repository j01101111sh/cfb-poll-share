# Project guide

Self-hosted Django app for college football stats, weighted rankings, and pre-kickoff predictive models backed by CFBD API data in PostgreSQL.

## Stack & Layout

- Python 3.14, Django 6.1 (template partials, built-in CSP, Tasks framework), PostgreSQL (dev/test/prod — never SQLite), Redis, WhiteNoise, `uv` (add deps via `uv add`, justify in PR).
- Domain apps at repo root: `core`, `accounts`, `stats`, `rankings`, `predictions`.
- Each app uses packages (`models/`, `views/`, `services/`, `tasks/`, `tests/`) with one module per model, view, service, or task (never a monolithic `models.py`).
- Never put the product name in package, module, or app names; use `SITE_NAME` only.
- One multi-stage Docker image runs `web`, `worker`, and `scheduler` via Compose overrides; Node is build-time only (`frontend/` -> `static/dist/`).

## Definition of Done & Data Rules

- Every PR must meet `docs/definition-of-done.md`.
- `model-integrity`: no post-kickoff information may reach a pick or baseline; locked models are immutable (edits fork); include a no-lookahead test.
- `quota-impact`: CFBD free tier is 1,000 calls/month; page requests never call CFBD, only background syncs through the single client; state calls per run and per month in the PR.
- Never commit secrets.

## Commands

- Full pre-push check: `scripts/check.sh` (runs ruff, ty, pre-commit, check, makemigrations --check, generate_config_reference --check, generate_stat_range_reference --check, and quiet pytest without the `slow` seed tests and coverage gates; add `--full` for the whole suite with coverage gates, as CI runs it)
- Subset tests: `uv run pytest -q --tb=short --no-cov <path>` (full `pytest` enforces coverage gates)
- Dev stack: `docker compose -f compose.yaml -f compose.dev.yaml up`
- Sync deps: `uv sync`

If a check fails for a reason outside your change, report it in the PR — do not invent a workaround.

## Core Conventions

- Class-based views; keep business logic and permission checks in `services/`, not views or templates.
- Strict `ty` typing (zero errors). Format suppressions with a same-line trailing reason: `# ty: ignore[rule]  # reason` or `# noqa: CODE  # reason`.
- Docstrings on every function and method, including tests. Comments for non-obvious logic only.
- Use `logging.getLogger(__name__)` (never `print`); never log CFBD keys, tokens, or passwords.
- Use `secrets` for tokens, slugs, and invite links (never `random`).
- Read settings only via the typed `env` helper; register new settings with type/default/description, update `.env.example`, and run `uv run python manage.py generate_config_reference`.
- Store datetimes as aware UTC. Pass JSON-serializable arguments only to tasks. Keep startup hooks (seeds, admin bootstrap) idempotent.
- Architecture changes: check `docs/adr/README.md` before designing; accepted ADRs are immutable (supersede with a new ADR).
- Workflow: one issue per PR, no unrelated refactors, never commit to `main`, never enable auto-merge (Josh merges PRs). Use the `pr-workflow` skill when branching or opening a PR.
