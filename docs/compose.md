# Compose stack

`compose.yaml` at the repository root is the file self-hosters copy. It runs
the one image (see [docker.md](docker.md)) as three services next to
PostgreSQL and Redis. `compose.dev.yaml` is an override for working on the
code.

## Running it

```sh
# In a directory holding compose.yaml and, optionally, a .env file:
docker compose up -d
```

Then open `http://localhost:8000`. On first start every application container
waits for PostgreSQL, migrates under an advisory lock (only the first has
anything to apply) and starts its role. `docker compose ps` shows `web` as
`healthy` once `/healthz` answers, and `http://localhost:8000/readyz` reports
the database, cache, migrations and worker heartbeat.

The `.env` file is optional. Every variable in `.env.example` can go in it and
reaches the application containers. Two are fixed by the stack and ignored if
set there: `DATABASE_URL` and `REDIS_URL` always point at the `postgres` and
`redis` services, so a `.env` copied from `.env.example` for local development
cannot send the containers to `localhost`.

An empty `.env` is enough. On first start the entrypoint generates
`SECRET_KEY` and `FIELD_ENCRYPTION_KEY` into the `app-data` volume, and every
role reads the same files from then on (see "Secret keys" in
[docker.md](docker.md)). Keep that volume: losing it logs everyone out and
makes encrypted settings unreadable.

## Services

| Service     | Image                               | Command     | Health                                       | Stop grace period |
| ----------- | ----------------------------------- | ----------- | -------------------------------------------- | ----------------- |
| `web`       | `ghcr.io/j01101111sh/cfb-poll-share` | `web`       | the image's `/healthz` check                 | 40 s              |
| `worker`    | same                                | `worker`    | none; `/readyz` reports its heartbeat        | 5 min (`WORKER_STOP_GRACE_PERIOD`) |
| `scheduler` | same                                | `scheduler` | none                                         | 30 s              |
| `postgres`  | `postgres:16-alpine`                | default     | `pg_isready` on the application database     | 30 s              |
| `redis`     | `redis:7-alpine`                    | cache only  | `redis-cli ping`                             | default (10 s)    |

The three application services start only after `postgres` and `redis`
report healthy (`depends_on: condition: service_healthy`). They do not wait
for each other: the entrypoint's advisory lock already serialises migrations.

Grace periods: on `docker compose stop`, Gunicorn gives requests 30 s
(`graceful_timeout` in `config/gunicorn.py`), so `web` gets 40 s. The worker
finishes the task it is running; after the grace period Docker kills it, the
stale-task reaper marks the task failed and its next scheduled run repeats the
work (ADR 0003). Raise `WORKER_STOP_GRACE_PERIOD` if long syncs are cut off.

Only `web` publishes a port. PostgreSQL and Redis are reachable only on the
stack's own network. Every service rotates its JSON log at 10 MB, keeping
three files.

## Volumes

| Volume          | Mounted at                  | Holds                                                        |
| --------------- | --------------------------- | ------------------------------------------------------------ |
| `postgres-data` | `/var/lib/postgresql/data`  | the database: synced seasons, users, rankings, predictions    |
| `redis-data`    | `/data` in `redis`          | cache snapshots; safe to lose                                 |
| `app-data`      | `/data` in every app role   | files the app writes itself, such as generated secret keys    |
| `backups`       | `/backups` in `backup`      | backups, with the optional `backup` profile (unless `BACKUP_PATH` is a host directory) |

The project is named `cfb`, so the volumes are `cfb_postgres-data` and so on.
`docker compose down` keeps them; `docker compose down --volumes` deletes them
and everything in them. Back up `postgres-data` and `app-data` together;
the optional `backup` profile does it for you (see [backup.md](backup.md)).

## Image tags and upgrades

The image is referenced by a release tag (`IMAGE_TAG`, default the release
this file ships with), so `docker compose pull` never jumps to a new version
by itself. Back up first and read [UPGRADING.md](../UPGRADING.md). To upgrade, set `IMAGE_TAG` to the new release in `.env`, then:

```sh
docker compose pull
docker compose up -d
```

`IMAGE_TAG=latest` follows every release automatically. It is opt-in: an
upgrade then happens whenever you pull, including its migrations. Images are
published by E2-05; until the first release, build the image locally (see
[docker.md](docker.md)) and tag it `ghcr.io/j01101111sh/cfb-poll-share:0.1.0`.

## Stack variables

These are read by Compose itself, not by Django. They are listed, commented
out, at the end of `.env.example`. Put them in `.env` or the shell environment.

| Variable                   | Default | Meaning                                                                                       |
| -------------------------- | ------- | --------------------------------------------------------------------------------------------- |
| `IMAGE_TAG`                | `0.1.0` | Image tag for the three roles. `latest` opts in to automatic upgrades.                        |
| `HTTP_PORT`                | `8000`  | Host port that serves the app.                                                                |
| `POSTGRES_DB`              | `cfb`   | Database name.                                                                                |
| `POSTGRES_USER`            | `cfb`   | Database user.                                                                                |
| `POSTGRES_PASSWORD`        | `cfb`   | Database password. Use URL-safe characters only, because it is placed into `DATABASE_URL`.    |
| `WORKER_STOP_GRACE_PERIOD` | `5m`    | How long `docker compose stop` lets the running task finish.                                  |
| `BACKUP_KEEP`, `BACKUP_INTERVAL`, `BACKUP_PATH` | `7`, `86400`, `backups` | Settings of the optional `backup` profile; see [backup.md](backup.md). |
| `APP_BASE_URL`             | `http://localhost:8000` | Address people use to reach the app. Set it to the server's LAN address, Tailscale name or proxy URL to reach it from other machines; see [base-url.md](base-url.md). |

PostgreSQL applies `POSTGRES_*` only when it creates the database, on the
first start with an empty `postgres-data` volume. Changing them later does not
change the existing database; change the password with `ALTER USER` first.
The password default is acceptable only because PostgreSQL is not published
outside the stack; set your own anyway.

`CFBD_API_KEY` in `.env` reaches the containers like any other variable. The
first sync when a key appears arrives with E5-13.

## Development stack

```sh
docker compose -f compose.yaml -f compose.dev.yaml up
```

The override:

- builds the image from the checkout as `cfb-poll-share:dev`, so it never
  replaces a pulled release image;
- runs as a separate project, `cfb-dev`, with its own containers and volumes;
- bind-mounts the checkout at `/app` in `web`, `worker` and `scheduler`, and
  selects `config.settings.dev` (`DEBUG` on);
- runs `web` with the entrypoint's `runserver` role: it still waits for
  PostgreSQL and migrates, then starts `manage.py runserver 0.0.0.0:8000`,
  which reloads on code changes;
- adds a `frontend` service (`node:24-slim`) that runs `npm ci` and then
  `npm run dev` (`vite build --watch`), writing `static/dist/` into the
  checkout for runserver to serve;
- publishes PostgreSQL on `127.0.0.1:5432` (`DEV_POSTGRES_PORT` to change it)
  as `postgres:postgres` with database `cfb`, which is exactly what
  `uv run pytest` connects to by default (see [testing.md](testing.md)).

The dev image also holds the [debug toolbar](debug-toolbar.md). Add `--build`
once if your `cfb-poll-share:dev` image is older than the toolbar.

`db_worker` never reloads, so restart it after changing task code:
`docker compose -f compose.yaml -f compose.dev.yaml restart worker`.

On Linux, the frontend container runs as root, so files it writes to
`static/dist/` are owned by root. Delete them with `sudo` if a host-side
`npm run build` cannot replace them.
