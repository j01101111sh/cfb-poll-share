# Testing

The suite runs with `uv run pytest`. It needs a PostgreSQL server reachable
through `DATABASE_URL` (the default is
`postgres://postgres:postgres@localhost:5432/cfb`); the dev Compose stack
provides one. pytest-django creates and reuses a `test_` database, so the
settings module is `config.settings.test` and nothing else needs configuring.

## What every run enforces

- **PostgreSQL, never SQLite.** `config/tests/test_settings.py` fails if the
  test database is anything else.
- **No network.** `addopts` passes `--disable-socket --allow-unix-socket` to
  [pytest-socket](https://github.com/miketheman/pytest-socket). Opening an
  internet socket or resolving a host name raises `SocketBlockedError`.
  PostgreSQL still works because the test settings resolve the database host
  once while loading (`config.database.pin_host_address`) and hand libpq the
  address as `hostaddr`.
- **Coverage.** Coverage counts branches as well as lines
  (`[tool.coverage.run] branch`), and the `e2e/` suite is omitted because pytest
  does not run it. The run fails below 93% overall
  (`[tool.coverage.report] fail_under`) or below 90% of lines in any
  `services/` package (`services_cov_fail_under`, checked by
  `core/tests/support/coverage_gate.py` after pytest-cov saves its data).
  Running a subset of the tests will usually fail these gates; add `--no-cov`
  while iterating. `__str__` methods are left out of both gates
  (`[tool.coverage.report] exclude_lines`).
  CI also sends the coverage report to Codecov, which shows it on the pull
  request. The gates above still decide pass or fail; see
  [ci.md](ci.md#coverage-on-pull-requests).

## Parallel runs

`addopts` passes `-n auto`, so [pytest-xdist](https://pytest-xdist.readthedocs.io/)
spreads tests across one worker per CPU. pytest-django gives each worker its
own `test_cfb_gwN` database, and pytest-cov combines the workers' coverage, so
the gates above still apply. On a 4-core machine the full suite took about 45s
instead of 122s.

- `--dist loadgroup` keeps tests marked `@pytest.mark.xdist_group("name")` on
  one worker. The demo community seed tests use it so the 10 to 30 second seed
  runs once, in a module-scoped fixture (`seeded_database`) that rolls back at
  the end. Tests that need an empty warehouse go in a separate module.
- Tests marked `@pytest.mark.slow` (the seed tests, 10 seconds or more each) are
  skipped by `scripts/check.sh`, which also runs without the coverage gates.
  Use `scripts/check.sh --full`, or plain `uv run pytest`, for the whole suite
  with the gates; CI always does.
- Use `-n 0` to run in one process, for example with a debugger or `-s`.
- Tests must not depend on order or on another test's rows. Factory
  `cfbd_id` sequences start at 9,000,000 (90,000,000 for players) so they
  never collide with the small ids tests pass explicitly.
- After a schema change, add `--create-db` once so every worker database is
  rebuilt.

## Factories

Every model has a [factory_boy](https://factoryboy.readthedocs.io/) factory in
its app's `tests/factories/` package, one module per model, exported from the
package `__init__`. `core/tests/test_factories.py` fails when a model in a
domain app (or the user model) has no factory, and checks that each factory
saves two distinct rows that pass `full_clean()`.

```python
from accounts.tests.factories import UserFactory

owner = UserFactory.create()
staff = UserFactory.create(staff=True)
admin = UserFactory.create(superuser=True)
```

Factory users share the password in `accounts.tests.factories.user.DEFAULT_PASSWORD`,
so `client.login(username=user.username, password=DEFAULT_PASSWORD)` works.

## Recorded CFBD responses

Tests never call the CollegeFootballData API. Recorded response bodies live in
`core/tests/fixtures/cfbd/` as JSON, one file per response. Load one by name:

```python
def test_parses_games(cfbd_fixture):
    games = cfbd_fixture("games_example")
```

or call `core.tests.support.cfbd_fixtures.load_cfbd_fixture` directly. The
folder's README explains how to record a new response.

`manage.py record_cfbd_fixtures --season <year>` records one response per
sync endpoint (15 calls) and `stats/tests/test_recorded_cfbd_fixtures.py` checks
the parsers against them. Files named `*_example.json` are hand-written.

**Recordings are synthetic.** CFBD's terms do not allow republishing its data
and this repository is public, so the recorder runs every body through
`stats/services/cfbd_anonymizer.py` before writing it. Names and ids are
invented and numbers are nudged, while keys, types, nulls, enumerations and the
real data's edge cases are kept. There is no option to write a raw body. Never
commit a raw CFBD response by hand either; see the folder's README.

## Frozen clock

Locks, schedules and season boundaries are tested on a frozen clock, built on
[time-machine](https://github.com/adamchainz/time-machine). Time does not tick
while frozen.

- `frozen_now` fixture: freezes at `DEFAULT_FROZEN_AT` (2026-09-05 16:00 UTC)
  and yields that datetime.
- `clock` fixture: freezes at the same instant and yields the traveller, so a
  test can `clock.shift(timedelta(hours=3))` or `clock.move_to(kickoff)`.
- `core.tests.support.clock.frozen_clock(at)`: a context manager for any aware
  instant. Naive datetimes are refused.

## N+1 queries

Every test fails when application code repeats a lazy query within one call.
[N+1 queries](n-plus-one.md) says how to read the error.

## Tasks

The test settings run tasks with Django's `ImmediateBackend`, so `enqueue()`
runs the task in-process and the result is available at once. When a test
asserts on *what was enqueued* (task, arguments, `run_after`) instead, request
the `enqueued_tasks` fixture: it swaps in `DummyBackend` for that test and
returns the live list of results.

```python
def test_lock_is_scheduled_at_kickoff(enqueued_tasks):
    schedule_lock(game)
    assert enqueued_tasks[0].task.run_after == game.kickoff
```

Tests about django-tasks-db itself (the scheduler, the stale-task reaper, the
prune) switch to it with `override_settings(TASKS=DATABASE_TASKS)` and can
insert rows with `make_db_task_result()`, both from
`core.tests.support.task_backends`. Test-only tasks live in
`core.tests.support.sample_tasks`.

django-types has no stubs for `django.tasks` yet; `typings/django-stubs/tasks/`
provides them, so no `ty` suppressions are needed.
