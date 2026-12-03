# Docker image

One image runs every role: `web` (Gunicorn), `worker` (`manage.py db_worker`)
and `scheduler` (`manage.py run_scheduler`). The `Dockerfile` at the repository
root builds it. The entrypoint and role commands arrive in E2-02, the Compose
stack in E2-03 and published multi-arch images in E2-05.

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

Until E2-02 adds the entrypoint, run migrations yourself first with the same
variables and `python manage.py migrate --noinput` as the command.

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

The CI `docker` job builds the image on every pull request and writes its
uncompressed and gzipped sizes of the exported filesystem to the job summary. At the time of writing the
image is about 180 MiB uncompressed and 57 MiB compressed.
