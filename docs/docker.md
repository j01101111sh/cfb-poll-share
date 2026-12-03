# Docker image

One image runs every role: `web` (Gunicorn), `worker` (`manage.py db_worker`)
and `scheduler` (`manage.py run_scheduler`). The `Dockerfile` at the repository
root builds it, and every container starts through the entrypoint described
below (E2-02). The Compose stack arrives in E2-03 and published multi-arch
images in E2-05.

## Build stages

| Stage      | Base                 | What it does                                                                                     |
| ---------- | -------------------- | ------------------------------------------------------------------------------------------------ |
| `frontend` | `node:24-slim`       | `npm ci` from `package-lock.json`, then `npm run build` into `static/dist/`                      |
| `python`   | `python:3.14-slim`   | `uv sync --frozen --no-dev` from `uv.lock` into the virtualenv at `/opt/venv`                    |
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
  -e SECRET_KEY=change-me \
  -e ALLOWED_HOSTS=localhost \
  -e DATABASE_URL=postgres://user:password@db-host:5432/cfb \
  -e REDIS_URL=redis://redis-host:6379/0 \
  cfb-poll-share:dev
```

The container migrates the database itself before it starts serving. Add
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

On every start, for every role, the entrypoint:

1. Runs the pre-setup hooks in `config.entrypoint.PRE_SETUP_HOOKS`, before
   Django reads its settings. A hook here may set environment variables, which
   the settings and the role inherit. The secret key hook (E3-02) goes here.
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

### Startup hooks

A startup hook is a callable that takes no arguments, named by its dotted path
in `STARTUP_HOOKS` (`config/settings/base.py`). Hooks run after migrations, in
list order, on every container start, so each must be idempotent: a second
start on the same database must change nothing. The planned order is the
StatDefinition seed (E5-03), then the admin bootstrap (E4-03).

Hooks log through the normal logging setup, which masks secrets. Anything that
must reach the operator verbatim, such as a one-time setup token, has to be
written to stderr directly instead of logged.

### Stopping

`docker stop` sends SIGTERM to the role:

- `web`: Gunicorn stops accepting connections and gives in-flight requests up
  to `graceful_timeout` (30 s, in `config/gunicorn.py`) to finish.
- `worker`: `db_worker` finishes the task it is running, then exits. A second
  signal kills the task.
- `scheduler`: finishes the current tick, then exits.

Docker's default stop timeout is 10 seconds, after which it sends SIGKILL. Set
the Compose `stop_grace_period` above 30 s for `web` and above the longest task
for `worker` (E2-03). SIGTERM during steps 1 to 3 exits at once with code 143;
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
seconds. That endpoint (E2-04) answers without touching the database and
before host validation, so the local request works whatever `ALLOWED_HOSTS`
holds. Until E2-04 merges, Docker reports the container as unhealthy even when
it serves pages.

Gunicorn's access log is off, so these probes do not fill the log. Django
still logs 4xx and 5xx responses.

## Image size

The CI `docker` job builds the image on every pull request, exports its
filesystem and writes the uncompressed and gzipped sizes to the job summary.
At the time of writing the image is about 180 MiB uncompressed and 57 MiB
compressed.
