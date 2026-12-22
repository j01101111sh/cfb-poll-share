# Docker image

One image runs every role: `web` (Gunicorn), `worker` (`manage.py db_worker`)
and `scheduler` (`manage.py run_scheduler`). The `Dockerfile` at the repository
root builds it, and every container starts through the entrypoint described
below (E2-02). The Compose stack that runs it is described in
[compose.md](compose.md) (E2-03). Ready-made images for amd64 and arm64 are
published to GHCR (see [Published images](#published-images)).

## Published images

`.github/workflows/publish.yml` publishes `ghcr.io/j01101111sh/cfb-poll-share`
as one manifest list for `linux/amd64` and `linux/arm64`, so the same tag
pulls the right image on an x86 server, a Raspberry Pi 4 or 5, or Apple
Silicon.

| Event                       | Tags                                                         |
| --------------------------- | ------------------------------------------------------------ |
| Push of tag `v1.2.3`        | `1.2.3`, `1.2`, `1`, `latest`, `sha-<commit>`                |
| Push of tag `v0.4.0`        | `0.4.0`, `0.4`, `latest`, `sha-<commit>` (no bare `0`)       |
| Push of tag `v1.3.0-rc.1`   | `1.3.0-rc.1`, `sha-<commit>` (pre-releases never move `latest` or `1.3`) |
| Push to `main`              | `edge`, `sha-<commit>`                                       |
| Pull request touching the image build | nothing; both platforms are built and started |

Pin a full version (`1.2.3`) in production and use `1.2` or `1` to pick up
fixes. `edge` follows `main` and may break.

How a run works:

1. Two `build` jobs run at once, `amd64` on `ubuntu-24.04` and `arm64` on
   `ubuntu-24.04-arm`. Each builds natively (no QEMU emulation) and pushes its
   image by digest only, with an SBOM and SLSA provenance (`mode=max`)
   attached as attestations. Layers are cached in the GitHub Actions cache,
   one scope per platform, so a run that changes only source files reuses
   the dependency layers.
2. Each build job pulls the digest it just pushed back from GHCR and runs
   `.github/scripts/smoke-test-image.sh` against it (E2-06). The script checks
   the image's architecture, starts the whole Compose stack (`compose.yaml`
   with `.github/smoke/compose.override.yaml` swapping in the image under
   test, plus a throwaway admin from `ADMIN_USERNAME` and `ADMIN_PASSWORD` on
   `web`, because with no admin every page redirects to `/setup/`), waits for
   `/readyz`, and then checks the login page at `/accounts/login/`, a
   content-hashed static file with far-future `immutable` cache headers, and
   that `/admin/` redirects to the admin login. `/readyz` only passes once the
   database, Redis, migrations and the worker all work, so this proves the
   published artifact runs on that architecture, not just the source tree. It
   runs the same way for release tags, natively on both architectures. If any
   step fails, the logs of every service are uploaded as the workflow
   artifact `smoke-logs-amd64` or `smoke-logs-arm64` (kept 7 days). Run it
   locally with `.github/scripts/smoke-test-image.sh <image> amd64`.
3. The `publish` job joins the two digests into one manifest list and tags it.

Every image carries the OCI labels `source`, `version`, `revision`,
`licenses` (MIT), `title`, `description`, `url` and `created`, and the same
values as annotations on the manifests and the list. Inspect them with:

```sh
docker buildx imagetools inspect ghcr.io/j01101111sh/cfb-poll-share:edge
docker buildx imagetools inspect ghcr.io/j01101111sh/cfb-poll-share:edge \
  --format '{{ json .Provenance }}'
docker buildx imagetools inspect ghcr.io/j01101111sh/cfb-poll-share:edge \
  --format '{{ json .SBOM }}'
```

### Version in the app

The build passes the primary tag as `APP_VERSION` (`1.2.3`, `edge`, or `sha-<commit>` on pull requests)
and the commit as `APP_COMMIT`. The Dockerfile stores both as environment
variables and the footer and admin show them. A local `docker build` without
`--build-arg` shows `dev`. The operations dashboard at `/ops/` does not show
the version; read it from the footer.

### Cutting a release

The full checklist is in [releasing.md](releasing.md). The tag step is:

```sh
git tag -a v0.1.0 -m "v0.1.0"
git push origin v0.1.0
```

### Repository and package settings

The workflow logs in with the job's `GITHUB_TOKEN` and asks for
`packages: write` itself, so no secret or personal access token is needed.
The first successful run on `main` creates the package. After that, an owner
should check, on the package's page under **Package settings**:

- **Manage Actions access** lists this repository with the **Write** role.
  A package created by this repository's workflow gets that automatically.
- **Danger Zone → Change visibility** is **Public** if anyone should pull
  without logging in. GHCR may create the package as private.

### Running a published image

```sh
docker pull ghcr.io/j01101111sh/cfb-poll-share:edge
docker run --rm -p 8000:8000 -v cfb-data:/data \
  -e APP_BASE_URL=http://localhost:8000 \
  -e DATABASE_URL=postgres://user:password@db-host:5432/cfb \
  -e REDIS_URL=redis://redis-host:6379/0 \
  ghcr.io/j01101111sh/cfb-poll-share:edge
```

Docker picks the image for the host's architecture. On Apple Silicon,
`docker image inspect --format '{{.Architecture}}' ghcr.io/j01101111sh/cfb-poll-share:edge`
prints `arm64`.

## Build stages

| Stage      | Base                 | What it does                                                                                     |
| ---------- | -------------------- | ------------------------------------------------------------------------------------------------ |
| `frontend` | `node:24-slim`       | `npm ci` from `package-lock.json`, then `npm run build` into `static/dist/`. Runs on the builder's own platform, since the bundle is the same for every architecture |
| `python`   | `python:3.14-slim`   | `uv sync --frozen --no-dev --no-default-groups` from `uv.lock` into the virtualenv at `/opt/venv`                    |
| `runtime`  | `python:3.14-slim`   | copies `/opt/venv`, the source and `static/dist/`, runs `collectstatic`, and drops to user `app` |

The runtime stage contains no Node, no uv, no compilers and no package caches.
It runs as `app` (uid and gid 10001), and the application files are owned by
root, so the running process cannot change them.

The build reads dependencies only from `uv.lock` and `package-lock.json`. A
stale lockfile fails the build instead of resolving again.

## Static files

`collectstatic` runs at build time with
`whitenoise.storage.CompressedManifestStaticFilesStorage` (set in the prod
settings). It writes a content-hashed and a gzipped copy of every file to
`/app/staticfiles`. WhiteNoise serves the hashed names with
`Cache-Control: max-age=315360000, public, immutable`, and the original names
with a short max-age.

## Building and running

```sh
docker build -t cfb-poll-share:dev .
docker run --rm -p 8000:8000 \
  -v cfb-data:/data \
  -e APP_BASE_URL=http://localhost:8000 \
  -e DATABASE_URL=postgres://user:password@db-host:5432/cfb \
  -e REDIS_URL=redis://redis-host:6379/0 \
  cfb-poll-share:dev
```

The container migrates the database itself before it starts serving, and
generates its secret keys into the `cfb-data` volume on first start (see
[Secret keys](#secret-keys)). Set `APP_BASE_URL` to the address people will
use; [base-url.md](base-url.md) covers LAN, Tailscale and reverse proxies. Add
`worker` or `scheduler` after the image name to run those roles instead.

## Entrypoint and roles

The image's `ENTRYPOINT` is `python -m config.entrypoint` and its default
`CMD` is `web`. Compose picks a role with `command: worker` or
`command: scheduler`. Anything after the role is passed on to the role's
command, for example `worker --batch` or `web --workers 4`.

| Role        | Runs                                                                      |
| ----------- | ------------------------------------------------------------------------- |
| `web`       | `python -m gunicorn --config python:config.gunicorn config.wsgi`          |
| `worker`    | `manage.py db_worker --queue-name '*' --no-reload --worker-id <hostname>` |
| `scheduler` | `manage.py run_scheduler`                                                 |
| `runserver` | `manage.py runserver 0.0.0.0:8000`, for the dev stack only                |

On every start, for every role, the entrypoint:

1. Runs the pre-setup hooks in `config.entrypoint.PRE_SETUP_HOOKS`, before
   Django reads its settings. A hook here may set environment variables, which
   the settings and the role inherit. The secret key hook (E3-02) runs here.
   A hook that finds the configuration unusable stops the container with
   exit code 2 and a one-line error.
2. Waits for PostgreSQL, retrying with backoff (0.5 s, doubling, at most 5 s
   apart). If no connection succeeds within `DB_WAIT_SECONDS` (default 60), it
   logs one error line and exits with code 1. Retries are logged by error type
   only, never with the connection URL.
3. Takes a PostgreSQL advisory lock, runs `migrate --noinput`, runs the
   startup hooks in `settings.STARTUP_HOOKS` in order, and releases the lock.
   Containers that start together wait for each other here, so only the first
   has anything to apply. The lock is tied to the database session, so a
   container that dies while holding it releases it.
4. Replaces itself with the role's command (`exec`). The role keeps the same
   PID, so `docker stop` signals it directly.

In dev, steps 2 and 3 are also written to
`$DATA_DIR/logs/startup-<role>-<timestamp>.log` (see
[logging](logging.md#container-startup)).

### Startup hooks

A startup hook is a callable that takes no arguments, named by its dotted path
in `STARTUP_HOOKS` (`config/settings/base.py`). Hooks run after migrations, in
list order, on every container start, so each must be idempotent: a second
start on the same database must change nothing. The StatDefinition seed (E5-03, `stats.services.seed_stat_definitions.seed_stat_definitions`, see `docs/stat-definitions.md`) and the admin bootstrap (E4-03,
`accounts.services.bootstrap.bootstrap_admin`) are registered, in that order.

Hooks log through the normal logging setup, which masks secrets. Anything that
must reach the operator verbatim, such as a one-time setup token, has to be
written to stderr directly instead of logged.

### Secret keys

Two keys must stay the same across restarts and upgrades:

| Variable               | Protects                                                                            | File in `DATA_DIR`     |
| ---------------------- | ----------------------------------------------------------------------------------- | ---------------------- |
| `SECRET_KEY`           | Sessions, password reset links and other signed values                              | `secret_key`           |
| `FIELD_ENCRYPTION_KEY` | Secrets stored encrypted in the database, such as a CFBD key set in the admin (E12-02) | `field_encryption_key` |

When a variable is unset or empty, the first pre-setup hook
(`config.secret_keys.ensure_secret_keys`) generates the key with `secrets`
(`token_urlsafe(50)` for `SECRET_KEY`, 32 random bytes in URL-safe base64 for
`FIELD_ENCRYPTION_KEY`), writes it to `DATA_DIR` (default `/data`) with mode
0600, and exports it to the role. Every later start reads the file back, so
the keys survive restarts and image upgrades as long as `/data` is a named
volume. The image creates `/data` owned by the `app` user, so a new named
volume mounted there is writable.

- **An environment variable always wins.** When it is set, its file is
  neither read nor written.
- **Containers starting together agree.** The file is written in full and
  then linked into place, so if `web`, `worker` and `scheduler` start at once
  on one volume, exactly one key is kept and all three use it.
- **Commands outside the entrypoint use the same keys.** The settings read
  the files too (without ever creating them), so
  `docker compose exec web python manage.py shell` works without
  `SECRET_KEY` in the environment.
- **Keys never reach the logs.** The hook logs only that it generated a key
  and where it saved it. Keys read from files are registered as secrets, so
  the log redaction filter masks them like any other secret variable.
- **Failures are loud.** An unwritable `DATA_DIR` or an empty key file stops
  the container with exit code 2 and says what to fix. An empty file is never
  replaced silently. A key file that other users can read is narrowed to 0600
  with a warning.

Without a volume at `/data`, a recreated container (for example after
`docker compose pull`) generates new keys. Back up the volume together with
the database.

#### Rotating SECRET_KEY

Set a new `SECRET_KEY` in the environment, or stop every container, delete
`secret_key` from the volume and start again to generate a new one. Either
way, everything signed with the old key stops working at once: every user is
logged out, and password reset and other signed links already sent stop
working. Stored data, including encrypted secrets, is not affected. Rotate
when the key may have leaked.

#### FIELD_ENCRYPTION_KEY

Do not delete or change this key. Values encrypted with it cannot be read
with any other key, so losing it means entering those secrets again (for
example the CFBD key in the admin). E12-02 documents how to rotate it.

### Stopping

`docker stop` sends SIGTERM to the role:

- `web`: Gunicorn stops accepting connections and gives in-flight requests up
  to `graceful_timeout` (30 s, in `config/gunicorn.py`) to finish.
- `worker`: `db_worker` finishes the task it is running, then exits. A second
  signal kills the task.
- `scheduler`: finishes the current tick, then exits.

Docker's default stop timeout is 10 seconds, after which it sends SIGKILL.
`compose.yaml` sets `stop_grace_period` to 40 s for `web` and 5 minutes for
`worker` (see [compose.md](compose.md)). SIGTERM during steps 1 to 3 exits at once with code 143;
a migration cut off this way rolls back, because each runs in a transaction.

The build arguments `PYTHON_VERSION`, `NODE_VERSION` and `UV_VERSION` pin the
toolchain. Keep `PYTHON_VERSION` in step with `.python-version` and
`NODE_VERSION` with `.nvmrc`; `config/tests/test_dockerfile.py` checks both.

## Web server

The default command is
`gunicorn --config python:config.gunicorn config.wsgi`. Gunicorn listens on
port 8000 and runs `WEB_CONCURRENCY` worker processes (default 2). A common
starting point is two to four workers per CPU core.

## Health check

The image's `HEALTHCHECK` requests `http://127.0.0.1:8000/healthz` every 30
seconds. That endpoint answers without touching the database and
before host validation, so the local request works whatever `ALLOWED_HOSTS`
holds.

Gunicorn's access log is off, so these probes do not fill the log. Django
still logs 4xx and 5xx responses.

## Image size

The CI `docker` job builds the image on every pull request, exports its
filesystem and writes the uncompressed and gzipped sizes to the job summary.
At the time of writing the image is about 180 MiB uncompressed and 57 MiB
compressed.
