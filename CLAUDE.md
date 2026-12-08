# Project guide for Claude

A self-hosted Django app for college football stats: leaderboards, custom weighted rankings, and predictive models that lock before kickoff and are graded against Vegas and the polls. Data comes from the CollegeFootballData (CFBD) API into a local PostgreSQL warehouse.

- Plan and issue order: `docs/PLAN.md` (epics E1–E13; issue IDs like `E5-07`)
- Definition of Done: `docs/definition-of-done.md`. Every PR must meet it.
- Decisions: `docs/adr/`. Read the relevant ADR before working in its area, and follow it.

## Stack
- Python 3.14, Django 6.1 (template partials, built-in CSP middleware, Tasks framework with an external worker), PostgreSQL, Redis, WhiteNoise
- TypeScript 7.0 and Tailwind, bundled into `static/dist/` at Docker build time. Nothing needs Node at runtime.
- uv for dependencies (`pyproject.toml` + committed `uv.lock`). There is no `requirements.txt`. Add packages with `uv add`, and justify each new one in the PR description.
- PostgreSQL everywhere, including dev and tests. Never SQLite.
- One multi-stage Docker image runs the `web`, `worker` and `scheduler` roles through Compose command overrides.

## Commands
- Install: `uv sync`
- Tests: `uv run pytest`
- Lint and format: `uv run ruff check .` and `uv run ruff format --check .`
- Types (strict, must be zero errors): `uv run ty check`
- System check: `uv run python manage.py check`
- Migration check (must pass): `uv run python manage.py makemigrations --check --dry-run`
- Frontend: `npm run typecheck` and `npm run build`
- Dev stack (Postgres, Redis, runserver, frontend watcher): `docker compose -f compose.yaml -f compose.dev.yaml up`

Run tests, ruff, ty and the migration check before every push. If a command does not exist yet because its E1 issue has not landed, say so in the PR. Do not invent a workaround.

## Layout
- `config/`: project package (settings split into `base`, `dev`, `test`, `prod`; entrypoint)
- Domain apps at the repo root: `core`, `accounts`, `stats`, `rankings`, `predictions`
- Each app has `models/`, `views/`, `services/`, `tasks/` and `tests/` packages, with one module per model, view, service or task (`stats/models/game.py`, never one big `models.py`).
- No package, module or app name contains the product name. The display name lives in the `SITE_NAME` setting only.

## Conventions
- Class-based views. Business logic, including permission checks, lives in `services/`, not in views or templates.
- Type everything so `ty` passes in strict mode. Every suppression names a rule code and gives a reason in a comment.
- Every function and method has a docstring, tests included. Comments explain non-obvious logic only.
- Use `logging.getLogger(__name__)`, never `print`. Never log the CFBD key, invite tokens, setup tokens or passwords.
- Use `secrets` for tokens, slugs and invite links, never `random`.
- Read configuration only through the typed `env` helper. Register each new setting with a type, default and description, add it to `.env.example`, and regenerate `docs/configuration.md` with `uv run python manage.py generate_config_reference`.
- Never commit secrets.
- Templates: no inline `<script>` or `style` attributes (the CSP is strict; use the nonce only when unavoidable). Interactive targets are at least 44×44 px, and pages must work at 360 px wide.
- Store datetimes as aware UTC.
- Tasks take JSON-serializable arguments only.
- Migrations and startup hooks (seeds, admin bootstrap) must be idempotent.

## Tests
- Setup, fixtures and helpers (factories, recorded CFBD responses, frozen clock, task backends) are described in `docs/testing.md`.
- Every feature ships with pytest-django tests in the same PR. Never delete, skip or weaken an existing test to make it pass.
- Tests never touch the network. CFBD responses come from recorded JSON fixtures.
- Time-dependent logic (locks, schedules, season boundaries) is tested on a frozen clock.
- Every bug fix adds a regression test that fails before the fix.
- New views and exports get permission tests for owner, other user, staff and anonymous.

## Rules that protect the data
- **Model integrity** (issues labelled `model-integrity`): no information from after kickoff may reach a pick or a baseline. Locked models are immutable; edits fork a new version. Each such PR includes a test proving no lookahead.
- **CFBD quota** (issues labelled `quota-impact`): the free tier is 1,000 calls a month. Page requests never call CFBD; only background syncs do, through the single CFBD client. Each such PR states the calls per run and per month.

## Workflow
- One issue per PR. No unrelated refactors.
- Branch from `main` as `<issue-id>-<short-slug>` (for example `e5-07-team-season-stats`). Never commit to `main` directly.
- Commit in small steps with descriptive messages.
- PR title: `[E5-07] <issue title>`. The body links the issue (`Closes #N`), says what changed, how to test it by hand, and anything you are unsure about, and ticks the Definition of Done checklist.
- If an issue is ambiguous or conflicts with this file, an ADR or the plan, comment on the issue with questions instead of guessing.
