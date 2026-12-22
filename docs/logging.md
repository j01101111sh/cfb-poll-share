# Logging

Everything logs through Python's `logging` to one console handler (stderr),
which Docker and Compose collect. `print` is banned by ruff's `T20` rules.

```python
import logging

logger = logging.getLogger(__name__)
logger.info("Synced %d teams for %d", count, season)
```

Pass values as arguments, not f-strings (ruff's `G` rules enforce this), so
that the redaction filter sees the rendered message.

## Format and level

- `LOG_LEVEL` sets the root and `django` logger levels (default `INFO`).
- `LOG_LEVELS` sets levels for single loggers on top of `LOG_LEVEL`, as a comma
  list: `LOG_LEVELS=stats.sync=DEBUG,django.db.backends=WARNING`. A logger
  and everything under it (`stats.sync.games`) follows its entry. Names and
  levels are checked at startup, and a bad entry stops the app with a message.
- `LOG_SQL=true` (dev settings only) logs every SQL query through
  `django.db.backends` at DEBUG, through the same redaction filters. Other
  settings ignore it and log a warning at startup, because queries can hold
  personal data. An explicit `LOG_LEVELS` entry for `django.db.backends` wins.
- `LOG_FORMAT` is `text` or `json`. Left empty it keeps the profile default:
  text in dev and test, JSON in prod. Set it to force JSON in dev or text in
  prod. An unknown value stops startup, like an unknown `LOG_LEVEL`.
- Timestamps are written in the zone named by the `SITE_TIME_ZONE` environment
  variable (America/New_York when unset), with the offset, so a line is unambiguous across a
  daylight saving change. Logging starts before the database is read, so a zone
  saved in the admin does not apply to logs. Set it in `.env` and restart.
- Dev and test write plain text:
  `2026-12-03 01:19:37.109-05:00 WARNING [b7a0875e3fdf8c21] django.request: Not Found: /x/`
- JSON (the prod default) writes one JSON object per line with `timestamp` (ISO 8601 with offset), `level`,
  `logger`, `request_id`, `message`, `exception` and `stack` when present, and
  any scalar `extra=` values.

## Background tasks

Every task run by the worker or the scheduler logs two lines from
`core/services/task_logging.py` (connected to the `django.tasks` signals, so no
task opts in):

- `Task started task_id=… task=stats.tasks.sync.run queue=default` at INFO.
- `Task finished task_id=… task=… status=SUCCESSFUL duration_ms=…` at INFO, or
  `Task failed task_id=… task=… duration_ms=… error=builtins.RuntimeError` at
  ERROR. Django's own task logger writes the traceback for a failure.

The `task_id` ties the lines to one run. Arguments are never logged, in case
they carry secrets.

## Slow requests and server errors

`RequestSummaryMiddleware` logs one WARNING line per request that takes at
least `SLOW_REQUEST_SECONDS` (default 2; 0 logs every request) or ends in a
5xx response:
`Request GET /leaderboards/ status=200 duration_ms=2412 slow=true`. The request
id is added like on any line. The query string is left out, health probes are
answered before the middleware runs, and `/setup/` and `/accounts/invite/` paths
are never logged here, so a token cannot appear.

## Gunicorn

`config/gunicorn.py` hands Gunicorn the same `LOGGING` config, so its own
messages (worker boot, timeouts, killed or restarted workers) use the console
handler, formatter and redaction filter like every other line, and are JSON in
prod. The access log is off by default (the `gunicorn.access` logger sits above
INFO) and Django still logs 4xx and 5xx responses.

Set `GUNICORN_ACCESS_LOG=true` for one line per request, such as
`172.18.0.1 "GET /rankings/ HTTP/1.1" 200 5123 38ms`. Successful `/healthz` and
`/readyz` probes are skipped, and invite and setup links are masked by the
console handler's redaction filter like any other line. It applies to the web
role only; `runserver` has its own access log.

## Command log files (dev)

In dev (`config.settings.dev`), `cfbd_backfill`, `export_cfbd_snapshot` and
`seed_dev_data` also write their log to a new file per run,
`$DATA_DIR/logs/<command>-<UTC timestamp>.log` (in the dev container,
`/workspace/.data/logs/`, which is gitignored). The command prints the path
first. The file uses the console's text format and the same redaction filters;
the newest 20 files per command are kept. Prod and the test suite leave
`COMMAND_LOG_DIR` unset and log to the console only. A backfill run by the
worker (without `--foreground`) logs through the worker's console, not a file.
To add another command, inherit from `core.log.command_file.FileLoggedCommand`.

### Container startup

In dev, every container start also writes
`$DATA_DIR/logs/startup-<role>-<UTC timestamp>.log`, one file per role, and
prints its path first. The dev stack's `runserver` counts as `web`. The file
holds the database wait, `migrate`'s output, each startup hook and the
"Starting the <role> role" line, plus the traceback when a start fails. It ends
when the role starts, so the role's own log is not in it.

stderr is not copied, so the one-time setup token stays out of the file; it is
in the console output (and `DATA_DIR/setup_token`). SQL logging (`LOG_SQL`) is
also left out, because query parameters can hold the token. Messages logged before
logging is configured, such as the first-run secret key warning, are console
only. The newest 20 files per role are kept. If the directory cannot be
written, the container logs a warning and starts anyway.

## Request ids

`RequestIdMiddleware` gives every request a fresh 16-character id and returns
it in the `X-Request-ID` response header, so a user can quote it in a bug
report. Every line logged while the request runs carries it. Lines logged
outside a request (startup, the task worker, management commands) show `-`.

## Secret redaction

The console handler masks secrets as `[REDACTED]` before any formatter runs.
It covers the message and its arguments, tracebacks, stack info and `extra=`
values.

- **Known values.** The values of every environment variable registered with
  `secret=True` are masked wherever they appear. Code that loads a secret from
  somewhere else, such as the CFBD key from the database, must call
  `core.log.redaction.register_secret(value)` once it has it.
- **Patterns.** Per-user secrets cannot be known in advance, so these are
  masked by shape: the segment after `/accounts/invite/` and `/setup/`, `Bearer`,
  `Basic` and `Token` credentials, URL passwords, and values after names that
  mention `token`, `secret`, `password` or an API key (`token=…`,
  `"password": "…"`, `X-Api-Key: …`). An `extra=` key with such a name is
  masked whatever its value.

Redaction is a safety net, not permission to log secrets. Never log them on
purpose.

## Sign-in events

Sign-ins and sign-outs are logged at INFO with the user id and client IP.
Failures and lockouts log at WARNING, always with `ip=` and never with the typed
username or password:

- `Sign-in failed` for any failed sign-in, including the Django admin login.
- `Sign-in lockout started` once, on the failure that reaches the per-IP or
  per-username limit (the username limit logs only its failure count).
- `Sign-in refused while locked out` for each attempt turned away.
