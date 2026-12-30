# Testing in a GitHub Codespace

The dev container (`.devcontainer/`) gives a codespace PostgreSQL, Redis,
Node, the Python and npm dependencies, migrations and a built frontend. It
starts the app only through a VS Code task (section 3), or by running `cfbup`.

## 1. Before you create it

- Optional: add a Codespaces secret named `CFBD_API_KEY` (GitHub Settings,
  Codespaces, Secrets, with this repository selected). The dev container
  declares it, so it arrives as an environment variable. An environment
  variable wins over the admin setting and makes it read-only there. Skip it
  to enter the key in the admin instead, where it is stored encrypted.
- Running the dev container in a local VS Code instead? Codespaces secrets do
  not exist there. Copy `.devcontainer/.env.example` to `.devcontainer/.env`
  (git-ignored) and fill in `CFBD_API_KEY`, and optionally `DEV_SEED_RELEASE`
  and `DEV_SEED_TOKEN`. Compose reads the file when the container is created,
  so run "Dev Containers: Rebuild Container" after changing it. Leave a line
  empty to leave that variable unset.
- Pick a 4-core machine. The container asks for 4 CPUs and 8 GB.

## 2. Create it and what starts

Code, Codespaces, Create codespace on your branch. The first build takes a few
minutes. It starts three containers: the workspace, `postgres:16` (user and
password `postgres`, database `cfb`) and `redis:7`. Then it runs:

1. `uv sync --frozen` and `npm ci`.
2. `pre-commit install --install-hooks` and `manage.py migrate`.
3. `npm run build` once when the codespace is created or updated, so
   `static/dist/` exists. It is not run on every start: that would race the
   Vite watcher that `cfbup` starts on open, and Vite refuses to run two
   builds of one project ("Found another Vite build process").
4. `manage.py seed_dev_data --if-empty`, which fills an empty database from the
   recorded CFBD responses with zero API calls (section 5), then adds demo
   members, rankings, models and forum posts
   ([`dev-seed.md`](dev-seed.md), section 6; sign in as `demo-ava` with
   `demo-pass-2025`). A failure here is reported and does not stop the
   codespace from being created.

These are already set for you:

| Variable | Value |
| --- | --- |
| `DJANGO_SETTINGS_MODULE` | `config.settings.dev` |
| `DATABASE_URL`, `REDIS_URL` | the `postgres` and `redis` containers |
| `DATA_DIR` | `/workspace/.data` (git-ignored; holds the generated secret keys) |
| `SYNC_ENABLED` | `false`, so the scheduler spends no CFBD calls until you say so |
| `APP_BASE_URL` | `https://<codespace>-8000.app.github.dev` (see below) |

Pages carry the [debug toolbar](debug-toolbar.md) on the right edge.

Terminal aliases: `cfbup`, `cfbweb`, `cfbworker`, `cfbscheduler`, `cfbresetdb`, `cfbseed`, `dj`
(manage.py), `djt` (pytest), `pcr` (pre-commit run), `npmw` (Vite watch).

`APP_BASE_URL` is computed in `/etc/bash.bashrc` from `CODESPACE_NAME` and
applies in interactive bash terminals. If a page answers 400 or a form fails
CSRF, run `echo $APP_BASE_URL` in a fresh terminal. Why it matters:
[`base-url.md`](base-url.md).

## 3. Start the app

The repository's `.vscode/tasks.json` starts everything when the codespace
opens: VS Code asks once to allow automatic tasks, then runs `cfbup` in a
dedicated terminal. To run it by hand, or if you declined, use one terminal:

```sh
cfbup   # one at a time; a second manual run exits with "already running"
# web on :8000, worker, scheduler and the Vite watcher; Ctrl-C stops all
```

`cfbup` runs [honcho](https://github.com/nickstenning/honcho) on
`Procfile.dev`, so the logs are interleaved with a `web`, `worker`,
`scheduler` or `frontend` prefix. The web process migrates, seeds stats, sets
up the admin and then serves; the setup token (section 4) is on its lines. A
process that is already running (a Vite watcher or worker you started by hand,
say) is reported as "already running" and left alone, and `cfbup` starts the
rest. To
run one process alone, or in separate terminals, use these instead:

```sh
cfbweb        # waits for the DB, migrates, seeds stats, sets up the admin, runs runserver on :8000
cfbworker     # runs background tasks; restart it after changing task code
cfbscheduler  # queues recurring jobs
npmw          # Vite watch, for frontend work
```

Use these rather than `manage.py runserver`. Only the entrypoint runs the
startup hooks (the stat definition seed and the first-admin bootstrap) and
generates `SECRET_KEY` and `FIELD_ENCRYPTION_KEY` into `DATA_DIR`. Without
the encryption key you cannot save the CFBD key in the admin.

To restart only the worker after changing task code, stop `cfbup` and start it
again, or run `cfbworker` in its own terminal and drop it from `Procfile.dev`
locally.

Open the Ports tab, then port 8000, then Open in Browser. Forwarded ports
are private to your GitHub login, which is what you want. If the page shows
`401 Unauthorized`, see [Troubleshooting](#8-troubleshooting).

## 4. First admin

Until an admin exists every page redirects to `/setup/`. Either:

- Copy the setup token printed (with the `/setup/` URL) when the web server
  starts. It is in the terminal running `cfbup` (its output is prefixed
  `web`) or `cfbweb`. Do not use `docker compose logs web`: the dev container
  has no `docker` CLI. Then pick a username and password on the page. A
  restart prints the same token until an admin exists. The token is also in
  `/workspace/.data/setup_token` (the banner prints the path), so
  `cat /workspace/.data/setup_token` works from any terminal.
- Or start the app as
  `ADMIN_USERNAME=admin ADMIN_PASSWORD='<a strong password>' cfbup` (or
  `cfbweb`). An
  existing account is never changed. Handy after a database reset.

Details: [`accounts.md`](accounts.md).

## 5. First sync and backfill

CFBD allows 1,000 calls a month on the free tier. Page views never call it;
only background syncs do, and every retry counts.

1. Set the key: the `CFBD_API_KEY` secret, or the admin at
   `/admin/core/sitesetting/cfbd-key/`. Its Test key button costs one call.
2. Price a run before spending anything:

   ```sh
   uv run python manage.py cfbd_backfill --seasons 2026 --dry-run
   ```

   The estimate in [`first-sync.md`](first-sync.md) predates later resources,
   so trust the dry run. Seasons already loaded cost nothing, and a plan that
   would use the reserve above `QUOTA_PAUSE_PERCENT` is refused.
3. Run it, either way asks you to confirm:

   ```sh
   uv run python manage.py cfbd_backfill --seasons 2026 --foreground  # no worker needed
   ```

   or as staff at `/ops/sync/` (needs the worker). See
   [`manual-sync.md`](manual-sync.md) and [`backfill.md`](backfill.md).
4. Check progress with `cfbd_backfill --seasons 2026 --status` or `/ops/`.

### Fill the database without spending calls

`manage.py seed_dev_data` (alias `cfbseed`) replays recorded CFBD responses
through the normal syncs. It makes **zero CFBD calls**, so a new codespace, or
one you just reset, has teams, games, stats, polls and lines straight away. It
refuses to run under production settings, and on a database that already has
games unless you add `--force`. A fresh codespace runs it once on create when
the database is empty. Full guide, including full snapshots and private
hosting: [`dev-seed.md`](dev-seed.md).

```sh
cfbseed                  # the small recorded sample in core/tests/fixtures/cfbd
cfbseed --force          # again, on a database that already has games
cfbseed --no-community   # warehouse data only, without demo members and content
cfbseed --no-demo-games  # demo members and content, but no synthetic games
cfbseed --release <you>/cfb-snapshots@snapshot   # full per-season snapshots
```

The default sample is a trimmed slice of one season, enough to click through
the app but not a whole season. For several full seasons, export one snapshot
per season and keep them in a private repository release; set the
`DEV_SEED_RELEASE` and `DEV_SEED_TOKEN` Codespaces secrets and new codespaces
seed from it by themselves. [`dev-seed.md`](dev-seed.md) has every step,
including the CFBD terms that limit where the data may be hosted.

Every successful CFBD response is also archived in the database, so a stat
that parses wrongly can be rebuilt with zero calls (see
[`cfbd-client.md`](cfbd-client.md)). `uv run python manage.py raw_archive_size`
shows what is stored. A database reset (section 7) deletes the archive too, so
the next sync spends calls again: avoid resetting between syncs while you test.

To let the scheduler sync by itself (`first_sync` loads the current season
within 5 minutes of a key and a worker appearing), remove `SYNC_ENABLED` from
`.devcontainer/compose.yaml` for this codespace, or export
`SYNC_ENABLED=true` before `cfbup` (or `cfbweb`, `cfbworker` and `cfbscheduler`).

A codespace stops after 30 idle minutes (the default), which also stops the
worker and scheduler. A run that was cut off resumes after the resources that
finished, with no repeat calls.

### The GitHub CLI

`gh` is installed in the dev container (the `github-cli` dev container
feature). In a codespace it authenticates with the codespace's `GITHUB_TOKEN`,
which is scoped to this repository only. That is enough for `gh api` and
releases on this repo, but not for a separate private snapshot repository or
for user Codespaces secrets (`gh secret set --app codespaces`). For those, run
`unset GITHUB_TOKEN && gh auth login` (or `gh auth refresh -s codespace` to add
scopes to an existing login), as the snapshot workflow in
[`dev-seed.md`](dev-seed.md) needs. Rebuild the codespace once after this
change lands so `gh` appears.

## 6. Tests and checks

```sh
uv run pytest --no-cov -n 0 path/to/test_file.py   # one file while iterating
uv run pytest                                       # full suite: xdist, coverage gates
uv run ruff check . && uv run ruff format --check .
uv run ty check
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
npm run typecheck && npm run build
uv run pre-commit run --all-files                   # or: pcr --all-files
```

Tests use their own `test_cfb*` databases on the same PostgreSQL and never
touch the network or your dev data. After a schema change add `--create-db`
once. Coverage gates fail on partial runs, hence `--no-cov` for a subset. See
[`testing.md`](testing.md). The `no-commit-to-branch` hook blocks commits on
`main`, so branch first.

## 7. Reset the database

This deletes every synced season, every account and the raw response archive
(so re-syncing spends CFBD calls again):

1. Stop the app (Ctrl-C in the `cfbup` terminal).
2. Run `cfbresetdb` (drops and recreates `cfb`, migrates, then runs the startup hooks so the first-admin setup token or `ADMIN_USERNAME`/`ADMIN_PASSWORD` admin is ready).
3. Run `cfbseed` to refill it, demo accounts included, with zero API calls (section 5), or leave it empty.
4. Restart `cfbup` and set up the admin again (section 4).

Redis holds only the cache and login throttles; `redis-cli -h redis flushall`
clears it. The keys in `/workspace/.data` survive, so a CFBD key re-entered in
the admin stays decryptable. Delete the codespace for a clean slate.

## 8. Troubleshooting

### `Found another Vite build process for this project`

Something else is already running a Vite build or watch. Usually `cfbup` is
already running in the terminal tab that opened with the codespace, or a
leftover `npm run dev` / `npmw` is. A second `cfbup` now stops with "cfbup is
already running". To clear a stray Vite process:

```sh
pkill -f 'vite build'
```

### `401 Unauthorized` at `https://<name>-8000.app.github.dev`

This comes from GitHub's port forwarding, not from the app. Private ports
need a GitHub login cookie for `*.app.github.dev`. A browser that blocks that
cookie (Firefox with Enhanced Tracking Protection, strict cookie settings, a
different GitHub account, or a pasted link opened in a new profile) is
rejected before the request reaches Django. Pick one fix:

1. **Make the port public.** In the Ports tab, right-click port 8000, choose
   Port Visibility, then Public. Or from a Codespace terminal:

   ```sh
   gh codespace ports visibility 8000:public -c "$CODESPACE_NAME"
   ```

   Anyone with the URL can then reach your dev app, so use this only while
   testing, and set it back with `8000:private` (Codespaces also resets it
   when the codespace restarts). Do not leave a codespace with real CFBD keys
   or accounts public.
2. **Keep it private and open it from the Ports tab.** Click the globe icon
   on the port 8000 row. This sets the login cookie for you. If Firefox still
   returns 401, allow cookies for `*.app.github.dev` (the shield icon in the
   address bar, then turn off Enhanced Tracking Protection for the site) and
   reload.

Also check that you are signed in to GitHub in that browser as the account
that owns the codespace. If you were already in the page when the codespace
restarted, reload it from the Ports tab.

### `403 CSRF verification failed. Origin checking failed - https://localhost:8000 does not match any trusted origins`

Port forwarding can hand Django a request that names `localhost` while your
browser uses the `*.app.github.dev` address, so the CSRF origin check rejects
every form POST (the setup page, login). The dev settings now trust
`http` and `https` origins for `localhost`, `127.0.0.1` and `[::1]` on the
`APP_BASE_URL` port and on port 8000 (the Codespaces address is https on 443,
so the port-8000 origins matter), plus every `*.github.dev` address, next to the Codespaces address itself. Production settings
are unchanged. If you still see it on an older checkout, pull and restart the
app, or as a stopgap run `export EXTRA_ALLOWED_HOSTS=localhost:8000` and
restart (`cfbup` or `cfbweb`).

### `PermissionError` on `~/.cache/pre-commit` while creating the container

Older versions of the dev container left `~/.cache` owned by root. Pre-commit
now keeps its cache in `/workspace/.data/pre-commit`, `~/.cache` is chowned on
create, and a failing `pre-commit install` no longer stops the migrate and seed
steps. Rebuild the container to pick this up, or run `pre-commit install` by
hand.

### Tests fail locally but pass in CI

The suite clears `DATA_DIR`, `SECRET_KEY`, `FIELD_ENCRYPTION_KEY`,
`SYNC_ENABLED` and `CFBD_API_KEY` from the environment for every test, so the
dev container's values (such as `SYNC_ENABLED=false`) cannot leak in.

### `devcontainer-lock.json`

VS Code pins the dev container features in `.devcontainer/devcontainer-lock.json`.
It is committed so builds are reproducible; update it with "Dev Containers:
Update lockfile" when you change a feature.
