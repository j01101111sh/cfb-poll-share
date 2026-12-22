# Continuous integration

One GitHub Actions workflow, `.github/workflows/ci.yml`, gates every pull
request and runs again on every push to `main`.

## Jobs

| Check (job name) | What it runs                                                                                                                     |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `ruff`           | `ruff check` and `ruff format --check` over the whole repository                                                                 |
| `ty`             | `ty check` in strict mode (settings in `pyproject.toml`)                                                                         |
| `pytest`         | `manage.py check`, the migration check, the configuration reference check (`generate_config_reference --check`), the stat range table check (`generate_stat_range_reference --check`) and `pytest`, with PostgreSQL 16 and Redis 7 service containers and the coverage gates    |
| `frontend`       | `npm ci`, `npm run typecheck` and `npm run build`                                                                                |
| `pre-commit`     | every other pre-commit hook on all files (ruff, ruff-format and ty are skipped because they have their own jobs)                 |
| `security`       | `check --deploy` on the prod settings with every HTTPS option on, `pip-audit` on the exported lockfile and `npm audit --omit=dev` (see [security.md](security.md)) |
| `image`          | builds the production image once per run, with a layer cache in the Actions cache, and shares it with `docker` and `e2e` as an artifact |
| `docker`         | checks the image from `image`: it has no Node, uv or compilers and runs as non-root, and reports its size in the job summary |
| `e2e pass (<viewport>, shard <i>/3)` | six jobs (desktop-1280 and phone-360, three shards each); each loads the image from `image`, starts it with Compose and runs a third of the browser tests in `e2e/` at one width, in parallel (see [e2e.md](e2e.md)) |
| `e2e`            | gathers the six passes into one check: passes when all passed, or when they were skipped on a documentation-only change |
| `backup`         | runs `.github/scripts/backup-restore-check.sh`: backs up a throwaway stack, deletes its volumes, restores onto a fresh one and compares (see [backup.md](backup.md)) |
| `docs`            | builds the documentation site with `sphinx-build -W` and uploads the HTML as an artifact (see [ADR 0010](adr/0010-documentation-site-with-sphinx.md)); not a required check. On `main`, `docs-pages.yml` also publishes it to GitHub Pages |

A `changes` job (`.github/scripts/changed-paths.sh`) checks which files a pull request touches. When it only changes Markdown, `docs/` or the issue templates, the `image`, `docker`, `e2e` and `backup` jobs are skipped at job level, so they report as skipped (which counts as passing) instead of leaving a required check pending. Pushes to `main` always run every job; `ruff`, `ty`, `pytest`, `frontend`, `pre-commit`, `security` and `docs` always run, because tests read `docs/`.

The jobs run in parallel. Each has a timeout of 10 minutes (15 for
`pytest`, `docker` and `e2e`), and a clean-cache run is expected to finish in under 10 minutes.

## Caching and cancellation

- `astral-sh/setup-uv` caches uv downloads (`enable-cache: true`), keyed on
  `uv.lock`. Every Python job installs with `uv sync --frozen`, so a stale
  lockfile fails instead of resolving again.
- `actions/setup-node` caches npm downloads, keyed on `package-lock.json`.
- The `image` job caches Docker layers (`type=gha`, scope `ci-image`), so a change to app code alone reuses the dependency layers.
- The `e2e` job caches the Playwright browser (`~/.cache/ms-playwright`), keyed on `uv.lock`. System libraries are reinstalled on every run.
- The `pre-commit` job caches hook environments, keyed on
  `.pre-commit-config.yaml`.
- A newer push to a pull request cancels that pull request's older run. Runs
  on `main` are never cancelled, so every merge commit gets a full result.

## Required status checks for `main`

Branch protection is set by a repository admin under **Settings → Branches**
(or **Settings → Rules → Rulesets**). Protect `main` with these settings:

- Require a pull request before merging.
- Require status checks to pass, and require branches to be up to date
  before merging.
- Required checks, from the "GitHub Actions" source:
  - `ruff`
  - `ty`
  - `pytest`
  - `frontend`
  - `pre-commit`

`security`, `docker`, `e2e` and `backup` are not required yet. `e2e` takes the longest of any job (a full image build, then two passes through a real browser), so make it required only after it has been stable for a while. `security` can start failing when a new advisory is published, which should not block unrelated PRs, and `docker` reports the image size on every run.

## Code scanning

A third workflow, `.github/workflows/codeql.yml`, runs CodeQL on pull
requests, pushes to `main` and weekly (Mondays). It analyzes Python,
JavaScript/TypeScript and the workflow files themselves, without a build.
Results appear under **Security → Code scanning**. Its checks,
`CodeQL (python)`, `CodeQL (javascript-typescript)` and `CodeQL (actions)`,
are not required. Keep GitHub's "Default setup" for code scanning turned
off, because GitHub rejects results from both setups.

## Automated review (CodeRabbit)

[CodeRabbit](https://www.coderabbit.ai/) reviews pull requests against `main`
and comments on them. It skips drafts until they are marked ready. It reads
the code of the pull request, `.coderabbit.yaml`, `CLAUDE.md` and
[definition-of-done.md](definition-of-done.md), and checks the change against
the project rules.

Its review is advisory. Its check is not required, it never blocks a merge or
turns on auto-merge, and the settings that would let it push commits are off.

Installing the CodeRabbit GitHub App is a step for the repository owner. Give
it access to this repository only.

## Publishing images

A second workflow, `.github/workflows/publish.yml`, builds the image for
`linux/amd64` and `linux/arm64` on native runners and pushes it to GHCR on
pushes to `main` (tag `edge`) and on `v*.*.*` tags (SemVer tags and
`latest`). Pull requests that change the `Dockerfile`, `.dockerignore`, a
lockfile, the Compose file, the smoke test or the workflow build and
smoke-test both platforms without pushing.
Its checks, `build (amd64)`, `build (arm64)` and `publish`, are not required.
See [Published images](docker.md#published-images).

A check only appears in the picker after it has run once, so open or update
a pull request first. The check names are the jobs' `name` values. Renaming
a job removes its old check, and a required check that never reports blocks
every merge, so update branch protection in the same change.
`core/tests/test_ci_workflow.py` fails if a job listed here goes missing.

## Running the same checks locally

```sh
uv run ruff check . && uv run ruff format --check .
uv run ty check
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py generate_config_reference --check
uv run python manage.py generate_stat_range_reference --check
uv run pytest
npm run typecheck && npm run build
uv run pre-commit run --all-files
```
