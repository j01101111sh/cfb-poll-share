# 0003. Task backend: django-tasks-db, with an in-house scheduler

- Status: Accepted (implemented in E1-07, #110)
- Date: 2026-12-03
- Issue: #109 (E1-06)
- Deciders: `j01101111sh`

## Context

Django 6.1 defines tasks (`@task`, `enqueue`, `run_after`, `TaskResult`) but
ships only `ImmediateBackend` and `DummyBackend`, which are for development and
tests. There is no worker and no periodic scheduling in core
([Tasks reference](https://docs.djangoproject.com/en/6.1/ref/tasks/)). The only
task changes in 6.1 are that `@task()` forwards extra keyword arguments to the
backend's task class and that `Task` and `TaskResult` can be pickled
([6.1 release notes](https://docs.djangoproject.com/en/6.1/releases/6.1/)).
Standard cron-style scheduling is still a proposal
([django/new-features#181](https://github.com/django/new-features/issues/181)),
and retries are split out to a separate proposal.

What this project needs from background work:

- **Per-game locks.** A pick must close at kickoff. Kickoff times come from
  CFBD and can move. Lock tasks are deferred with `run_after` to the kickoff
  time.
- **Recurring jobs.** Weekly in-season syncs, grading after games finish, and
  result pruning. These must stay inside the CFBD free tier of 1,000 calls a
  month, so a scheduler that bursts several missed runs after an outage is a
  quota risk.
- **Atomic enqueue.** Lock and grading tasks should be enqueued in the same
  transaction as the rows they act on, so a rollback cannot leave a task
  pointing at data that never existed, and a commit cannot lose its task.
- **Self-hosting.** One Docker image runs `web`, `worker` and `scheduler`
  through Compose command overrides. Postgres and Redis are already in the
  stack (E1-02). Fewer moving parts is better for people running it at home.

## Options considered

### A. django-tasks-db (database backend, `db_worker`)

[django-tasks-db](https://pypi.org/project/django-tasks-db/) 0.13.0 (28 Aug
2026, beta) by Jake Howard, the author of `django.tasks`. Tasks are rows in a
Postgres table. `db_worker` polls for `READY` rows whose `run_after` has passed
and claims one with `SELECT … FOR UPDATE SKIP LOCKED`, so several workers can
share a queue.

- Pro: enqueue is an `INSERT` in the caller's transaction. The prototype showed
  that a rollback removes the task together with the data.
- Pro: `supports_defer`, `supports_priority` and `supports_get_result` are all
  true. Deferred tasks wait in Postgres, so they survive restarts of any
  container.
- Pro: on Django 6.x it builds on `django.tasks` directly with no backport
  package, and it ships `py.typed`. Its only new runtime dependencies are
  `typing_extensions` and `django-stubs-ext`.
- Pro: results are rows, visible in the admin and in SQL, and the bundled
  `prune_db_task_results` command removes old ones.
- Con: beta, effectively one maintainer, and its classifiers list Django 5.2
  and 6.0, not 6.1. It ran without problems on Django 6.1.4 in the prototype.
- Con: no retries, and no recovery of tasks left `RUNNING` when a worker is
  killed (see below).
- Con: workers poll (default every second). At this project's volume that is
  negligible load on Postgres.

### B. django-tasks-rq (RQ on the existing Redis)

[django-tasks-rq](https://pypi.org/project/django-tasks-rq/) 0.12.0 (6 Feb
2026, beta), same author. Tasks become RQ jobs in Redis, run by
`manage.py rqworker --job-class django_tasks_rq.Job`.

- Pro: RQ is mature, push-based and well known. Redis is already running.
- Con: even on Django 6 it depends on the `django-tasks` backport package and
  subclasses its base classes, and it pulls in `django-rq`, `rq` and
  `rq-scheduler`.
- Con: enqueue is not part of the Postgres transaction. Every enqueue would
  need `transaction.on_commit`, which can still lose the task if the process
  dies between commit and the Redis write.
- Con: deferred lock jobs and queued work live in Redis. They survive a Redis
  restart only if Redis persistence (AOF) is configured and its volume kept,
  which turns Redis from a disposable cache into data to back up.
- Con: RQ keeps successful results for 500 seconds by default, so history for
  the sync ledger would need its own storage anyway.
- Con: RQ has no native priority; this backend can only put priority 100 at the
  front of the queue.

### Recurring jobs

1. **django-scheduled-tasks** 0.3.0
   ([forum post](https://forum.djangoproject.com/t/django-scheduled-tasks-running-periodic-background-tasks-with-the-6-0-task-framework/43672)).
   Decorators (`@periodic_task`, `@cron_task`) register schedules on top of any
   `django.tasks` backend, with a `run_task_scheduler` command and a run log
   table, so it survives restarts and collapses missed runs into one. It is an
   early single-author project, it adds pydantic and a cron library, it does
   not enqueue and update its run log in one transaction, and it has no guard
   against two scheduler processes enqueuing the same run.
2. **django-tasks-scheduler** 4.4.0. A mature scheduler, but it is its own
   Redis/RQ-style job system with its own configuration, not a layer on
   `django.tasks`. It would mean two task systems.
3. **Host cron or supercronic** running management commands. Works, but adds a
   binary to the image or setup on the host, and schedules would live outside
   the code and outside the tests.
4. **An in-house `scheduler` role.** A small management command in `core`
   that ticks every few seconds, reads code-defined schedules, and enqueues
   whatever is due. With option A, the claim, the enqueue and the advance of
   `next_run_at` happen in one transaction, and `SKIP LOCKED` makes a second
   scheduler process harmless. Estimated at about 150 lines plus tests.

## Decision

Use **django-tasks-db** as the task backend, run by `manage.py db_worker` in the
`worker` role. Write a small **in-house scheduler** command for the
`scheduler` role, with schedule state in Postgres, instead of adopting a
scheduling package. Redis stays for the cache, locks and rate limits only.
Per-game locks use `run_after` and are not driven by the scheduler.

## Consequences

### Wiring (E1-07)

- Pin `django-tasks-db>=0.13,<0.14` and add `django_tasks_db` to
  `INSTALLED_APPS`. In `base` settings, use
  `"BACKEND": "django_tasks_db.DatabaseBackend"`. Use queues `default`, `sync`
  and `locks`. The `test` settings use `ImmediateBackend` or `DummyBackend`
  unless a test is about the backend.
- `worker` runs
  `manage.py db_worker --queue-name '*' --no-reload --worker-id <host name>`.
  Set Compose `stop_grace_period` longer than the longest task, because
  `SIGTERM` lets the current task finish and a second signal or `SIGKILL`
  kills it.
- `scheduler` runs the new command. Schedules are declared in code, as an
  interval or a daily or weekly wall-clock time in a named time zone, so no
  cron library is needed. Each tick, inside one transaction, the scheduler
  selects due rows `FOR UPDATE SKIP LOCKED`, enqueues each task, and moves
  `next_run_at` to the first slot after now.
- Application code uses only the `django.tasks` API (`@task`, `enqueue`,
  `using`, `get_result`), so the backend can be swapped in settings. Only the
  stale-task reaper and admin views may import `django_tasks_db` models.

### Per-game locks (`run_after`)

- `run_after` in Django 6.1 must be an aware `datetime`. A naive datetime
  raises `InvalidTask`, and core Django does not accept a `timedelta` (some
  third-party docs show one, from the `django-tasks` backport). Pass the
  kickoff time in UTC.
- **A lock's correctness must never depend on the worker.** The service that
  saves a pick refuses it once `now >= kickoff`, using the stored kickoff. The
  lock task only does the follow-up work (snapshot, freeze, baseline capture),
  and must be idempotent.
- When a sync sees a kickoff move, it enqueues a new lock task for the new
  time. A lock task re-reads the game's kickoff when it runs and does nothing
  if the game is not due yet, so stale lock tasks are harmless.

### Retries

- Neither `django.tasks` nor django-tasks-db retries a failed task. Failures
  are recorded as `FAILED` with the exception class and traceback.
- Tasks must be idempotent. Where a retry is wanted, the task catches the
  transient error and re-enqueues itself with a later `run_after` and an
  `attempt` argument, up to a small cap. Any task that calls CFBD retries at
  most twice and logs each retry, because every retry costs quota.
- Syncs record their own outcome in the `SyncRun` ledger (E5-12). The next
  scheduled run, not an automatic retry, is the default recovery for a failed
  sync.

### Result retention

- The scheduler runs `prune_db_task_results` nightly: successful results kept
  14 days (the command's default), failed results 30 days. Both are settings
  read through the `env` helper.

### When the worker is down

- Enqueued and deferred tasks wait in Postgres. When the worker starts, it
  runs every `READY` task whose `run_after` has passed, highest priority first,
  then oldest `run_after` first. The prototype confirmed an overdue lock task
  runs straight away and a future one waits for its time.
- When the scheduler is down, a missed recurring job is enqueued **once** when
  it comes back, then its next run moves to the first future slot. An outage
  can never cause a burst of CFBD syncs.
- A worker killed mid-task (`SIGKILL`, OOM, power loss) leaves that row
  `RUNNING` forever; django-tasks-db does not reclaim it. E1-07 adds a
  scheduled reaper that marks `RUNNING` rows older than a per-queue timeout as
  `FAILED` and logs them. The task's own idempotency and the next scheduled
  run cover the lost work.
- A long `sync` task can delay a lock task when there is one worker. Locks are
  enforced at save time, so this is acceptable. If it becomes a problem, run a
  second worker with `--queue-name locks`.

### Follow-ups

- E1-07: wiring above, the scheduler command, the reaper, and tests on a
  frozen clock.
- E2-02 and E2-03: `worker` and `scheduler` role commands and Compose
  services, including `stop_grace_period`.
- Revisit this ADR if Django adds standard scheduling or retries to
  `django.tasks`, or if django-tasks-db stops tracking new Django releases.

### As built (E1-07)

- Recurring jobs are declared in each app's `schedules` module as a
  `RECURRING_JOBS` tuple of `RecurringJob(name, task, schedule)`, with
  `Every`, `Daily` or `Weekly` schedules (`core/services/schedules.py`).
- `manage.py run_scheduler` is the `scheduler` role (`--once` for one tick).
  State lives in `core.ScheduleState`; a new job waits for its first slot, and a
  changed schedule is re-planned without firing.
- `core` declares three jobs: `worker_heartbeat` (every
  `WORKER_HEARTBEAT_SECONDS`, into `core.WorkerHeartbeat` for E2-04),
  `fail_stale_tasks` (every 5 minutes, per-queue `TASK_TIMEOUT_*_MINUTES`) and
  `prune_task_results` (daily, 09:00 UTC).
- Every task's start, finish, duration and failure are logged with its id by
  handlers on the `django.tasks` signals (`core/services/task_logging.py`).
- django-types has no `django.tasks` stubs, so `typings/django-stubs/tasks/`
  provides them for `ty`. Delete them when django-types catches up.
- Tests run on `ImmediateBackend`; scheduler, reaper and prune tests switch to
  django-tasks-db with `override_settings`.

## Validation

A throwaway prototype (not committed) ran on Django 6.1.4, django-tasks-db
0.13.0 and PostgreSQL 16, with `runserver` and `db_worker` as separate
processes. It checked:

1. A view that creates a row and calls `enqueue()` inside `transaction.atomic()`
   returned a `READY` task id, and the worker later ran it. When the same view
   raised before commit, neither the row nor the task existed.
2. With the worker stopped, a lock task with `run_after` two hours in the past
   and one 5 seconds in the future were both enqueued. On start, the worker ran
   the overdue task at once and the other only after its `run_after`. A naive
   `run_after` raised `InvalidTask`.
3. A worker killed with `SIGKILL` mid-task left the row `RUNNING`. A fresh
   `db_worker --batch` did not pick it up, which is why the reaper is required.
4. Two scheduler ticks run at the same moment against a schedule three days
   overdue enqueued exactly one task, and moved `next_run_at` into the future.

Running a task in the Compose `worker` service was deferred to E2-03. There,
`docker compose up -d` on the built image started all five services; the
`scheduler` container enqueued `worker_heartbeat` and `fail_stale_tasks`, the
`worker` container ran both (`status=SUCCESSFUL` in its log), and `/readyz`
reported the worker as up. `docker compose stop` then stopped the worker
gracefully on SIGTERM. For E1-07, `run_scheduler` and `db_worker` were run side by
side against a local PostgreSQL: the scheduler enqueued the heartbeat and the
worker ran it and recorded its heartbeat row.
