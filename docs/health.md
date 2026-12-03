# Health and readiness

Two unauthenticated endpoints tell Docker, Compose and (later) the admin
dashboard whether an instance is working. Both return JSON and
`Cache-Control: no-cache`, and accept only `GET` and `HEAD`.

| Endpoint   | Question it answers                 | Touches                                    | Use it for                          |
| ---------- | ----------------------------------- | ------------------------------------------ | ----------------------------------- |
| `/healthz` | Is the web process up?              | Nothing                                    | Docker `HEALTHCHECK` (restarts)     |
| `/readyz`  | Can this instance serve real users? | PostgreSQL, Redis, migrations, worker      | Compose `depends_on`, dashboards    |

Use `/healthz` for anything that restarts containers. `/readyz` fails when the
database, Redis or the task worker is down, and restarting the web container
fixes none of those.

## `/readyz`

It returns 200 when every check passes and 503 otherwise:

```json
{
  "status": "unavailable",
  "checks": {
    "database": {"ok": true},
    "cache": {"ok": true},
    "migrations": {"ok": true},
    "worker": {"ok": false, "reason": "no worker heartbeat yet"}
  },
  "reason": "worker: no worker heartbeat yet"
}
```

- **database**: `SELECT 1` on the default database.
- **cache**: writes a random value to the default cache (Redis) and reads it
  back.
- **migrations**: fails while any migration is unapplied, for example during a
  deploy.
- **worker**: fails unless a task worker sent a heartbeat in the last
  `WORKER_HEARTBEAT_MAX_AGE_SECONDS` (default 180). Workers send one every
  `WORKER_HEARTBEAT_SECONDS` (default 60), so a fresh install reports this
  check as failed until the worker's first heartbeat.

When the database is down, the migration and worker checks are reported as
skipped instead of run. Reasons are short and public; the underlying errors go
to the log at `WARNING`.

## How the endpoints bypass the rest of the stack

`HealthCheckMiddleware` sits right after `RequestIdMiddleware` and answers the
two paths itself. Probes therefore skip `ALLOWED_HOSTS` validation (Docker
probes `localhost`), HTTPS redirects, sessions, authentication and any rate
limit added later. Only the exact paths are served this way; `/healthz/` is an
ordinary 404.

## Logging

Successful checks log nothing at `INFO`. Failed checks log a `WARNING` from
`core.services.readiness`, and Django logs the 503. The `django.server` access
log (runserver) drops successful probe lines.
