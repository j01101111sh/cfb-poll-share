"""Tests for database preparation at container start (``core.services.startup``)."""

import threading
from collections.abc import Sequence

import pytest
from django.contrib.auth.models import Group
from django.db import OperationalError, close_old_connections, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings

from core.services import startup
from core.services.startup import (
    PREPARE_LOCK_KEY,
    DatabaseUnavailableError,
    StartupHook,
    advisory_lock,
    load_startup_hooks,
    prepare_database,
    run_startup_hooks,
    wait_for_database,
)
from core.tests.support import startup_hooks
from core.tests.support.startup_hooks import SEED_GROUP_NAMES

SEED_HOOK = "core.tests.support.startup_hooks.seed_groups"
SLOW_HOOK = "core.tests.support.startup_hooks.slow_hook"


class FakeClock:
    """A monotonic clock that only moves when ``sleep`` is called."""

    def __init__(self) -> None:
        """Start at zero with no sleeps recorded."""
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        """Return the current fake time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Advance the fake time and record the delay."""
        self.sleeps.append(seconds)
        self.now += seconds


class FlakyConnection:
    """A connection that fails a set number of times before it opens."""

    def __init__(self, failures: int) -> None:
        """Fail the first ``failures`` attempts."""
        self.failures = failures
        self.attempts = 0
        self.closed = 0

    def ensure_connection(self) -> None:
        """Raise ``OperationalError`` until the failures run out."""
        self.attempts += 1
        if self.attempts <= self.failures:
            raise OperationalError("connection refused")

    def close(self) -> None:
        """Count closes."""
        self.closed += 1


def test_wait_returns_after_database_answers_with_growing_backoff() -> None:
    """Failed attempts back off 0.5, 1, 2, 4 s, then the first success returns."""
    clock = FakeClock()
    flaky = FlakyConnection(failures=4)
    attempts = wait_for_database(
        60, connection=flaky, sleep=clock.sleep, monotonic=clock.monotonic
    )
    assert attempts == 5
    assert clock.sleeps == [0.5, 1.0, 2.0, 4.0]
    assert flaky.closed == 4


def test_wait_backoff_is_capped() -> None:
    """The delay stops growing at the cap."""
    clock = FakeClock()
    flaky = FlakyConnection(failures=7)
    wait_for_database(
        600, connection=flaky, sleep=clock.sleep, monotonic=clock.monotonic
    )
    assert clock.sleeps[-3:] == [5.0, 5.0, 5.0]


def test_wait_gives_up_after_timeout_with_clear_message() -> None:
    """With no database, the wait never sleeps past the timeout, then raises."""
    clock = FakeClock()
    flaky = FlakyConnection(failures=1_000)
    with pytest.raises(DatabaseUnavailableError, match="within 10 seconds"):
        wait_for_database(
            10, connection=flaky, sleep=clock.sleep, monotonic=clock.monotonic
        )
    assert clock.now == pytest.approx(10)


def test_wait_logs_retries_without_connection_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Each retry is logged by error type, never with the connection URL."""
    clock = FakeClock()
    wait_for_database(
        60,
        connection=FlakyConnection(failures=1),
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    retries = [r.getMessage() for r in caplog.records if "not ready" in r.getMessage()]
    assert retries == [
        "PostgreSQL is not ready (attempt 1, OperationalError); retrying in 0.5 s"
    ]


@pytest.mark.django_db
def test_wait_uses_default_database() -> None:
    """Against the real test database the first attempt succeeds."""
    assert wait_for_database(1) == 1


def _lock_is_free(key: int) -> bool:
    """Return whether another session could take ``key`` right now."""
    result: dict[str, bool] = {}

    def probe() -> None:
        """Try the lock from a separate connection, and release it if taken."""
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
                row = cursor.fetchone()
                result["free"] = bool(row and row[0])
                if result["free"]:
                    cursor.execute("SELECT pg_advisory_unlock(%s)", [key])
        finally:
            connection.close()

    thread = threading.Thread(target=probe)
    thread.start()
    thread.join()
    return result["free"]


@pytest.mark.django_db(transaction=True)
def test_advisory_lock_is_held_inside_block_and_released_after() -> None:
    """Another session cannot take the key inside the block, and can afterwards."""
    with advisory_lock():
        assert not _lock_is_free(PREPARE_LOCK_KEY)
    assert _lock_is_free(PREPARE_LOCK_KEY)


@pytest.mark.django_db(transaction=True)
def test_advisory_lock_waits_for_holder(caplog: pytest.LogCaptureFixture) -> None:
    """A second session logs that it is waiting, then gets the lock once released."""
    holding = threading.Event()
    release = threading.Event()

    def hold() -> None:
        """Take the lock from another session until told to release it."""
        try:
            with advisory_lock():
                holding.set()
                release.wait(5)
        finally:
            connection.close()

    holder = threading.Thread(target=hold)
    holder.start()
    assert holding.wait(5)
    timer = threading.Timer(0.3, release.set)
    timer.start()
    with advisory_lock():
        assert release.is_set()
    holder.join()
    assert "Another container is preparing the database; waiting" in caplog.messages


def test_load_startup_hooks_rejects_non_callables() -> None:
    """A path that names a non-callable fails loudly instead of being skipped."""
    with pytest.raises(TypeError, match="not callable"):
        load_startup_hooks(["core.tests.support.startup_hooks.NOT_CALLABLE"])


def test_run_startup_hooks_runs_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hooks run one after another, in the order they are listed."""
    calls: list[str] = []

    def first() -> None:
        """Record the first call."""
        calls.append("first")

    def second() -> None:
        """Record the second call."""
        calls.append("second")

    def fake_load(paths: Sequence[str]) -> list[StartupHook]:
        """Return the two recording hooks."""
        return [first, second]

    monkeypatch.setattr(startup, "load_startup_hooks", fake_load)
    run_startup_hooks(["a.first", "b.second"])
    assert calls == ["first", "second"]


def _schema() -> set[tuple[str, str, str]]:
    """Return every (table, column, type) in the public schema."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name, data_type "
            "FROM information_schema.columns WHERE table_schema = 'public'"
        )
        return {(str(t), str(c), str(d)) for t, c, d in cursor.fetchall()}


def _applied_migrations() -> list[tuple[str, str]]:
    """Return the applied migrations recorded in ``django_migrations``."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT app, name FROM django_migrations ORDER BY id")
        return [(str(app), str(name)) for app, name in cursor.fetchall()]


@pytest.mark.django_db(transaction=True)
@override_settings(STARTUP_HOOKS=[SEED_HOOK])
def test_second_start_changes_no_schema_and_no_seed_rows() -> None:
    """Preparing twice leaves the schema, migration history and seed rows unchanged."""
    prepare_database(5)
    schema = _schema()
    migrations = _applied_migrations()
    seeds = list(Group.objects.order_by("pk").values_list("pk", "name"))

    prepare_database(5)

    assert _schema() == schema
    assert _applied_migrations() == migrations
    assert list(Group.objects.order_by("pk").values_list("pk", "name")) == seeds
    assert {name for _, name in seeds} == set(SEED_GROUP_NAMES)
    # Nothing is left to apply after a start.
    executor = MigrationExecutor(connection)
    assert executor.migration_plan(executor.loader.graph.leaf_nodes()) == []


@pytest.mark.django_db(transaction=True)
@override_settings(STARTUP_HOOKS=[SLOW_HOOK])
def test_containers_starting_together_take_turns() -> None:
    """Two simultaneous starts never run migrate and the hooks at the same time."""
    startup_hooks.slow_hook_runs.clear()
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def start() -> None:
        """Prepare the database as one container would."""
        try:
            barrier.wait(5)
            prepare_database(5)
        except BaseException as error:  # collected for the main thread to assert on
            errors.append(error)
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert errors == []
    first, second = sorted(startup_hooks.slow_hook_runs)
    assert first[1] <= second[0]


@pytest.fixture
def no_migrate(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace ``migrate`` with a recorder, for tests about the order of steps."""
    calls: list[str] = []

    def fake_migrate() -> None:
        """Record that migrate ran."""
        calls.append("migrate")

    monkeypatch.setattr(startup, "migrate", fake_migrate)
    return calls


@pytest.mark.django_db(transaction=True)
@override_settings(STARTUP_HOOKS=["a.hook"])
def test_prepare_waits_then_migrates_then_runs_hooks(
    monkeypatch: pytest.MonkeyPatch, no_migrate: list[str]
) -> None:
    """The steps run in order: wait, migrate, hooks, with the hooks from settings."""

    def fake_wait(seconds: float) -> int:
        """Record the wait and report one attempt."""
        no_migrate.append(f"wait {seconds:g}")
        return 1

    def fake_hooks(paths: Sequence[str]) -> None:
        """Record which hooks would run."""
        no_migrate.append(f"hooks {list(paths)}")

    monkeypatch.setattr(startup, "wait_for_database", fake_wait)
    monkeypatch.setattr(startup, "run_startup_hooks", fake_hooks)
    prepare_database(7)
    assert no_migrate == ["wait 7", "migrate", "hooks ['a.hook']"]


def test_prepare_stops_when_database_never_answers(
    monkeypatch: pytest.MonkeyPatch, no_migrate: list[str]
) -> None:
    """If the wait fails, nothing is migrated."""

    def unavailable(seconds: float) -> int:
        """Fail as the real wait does after its timeout."""
        raise DatabaseUnavailableError(f"not within {seconds:g} seconds")

    monkeypatch.setattr(startup, "wait_for_database", unavailable)
    with pytest.raises(DatabaseUnavailableError):
        prepare_database(1)
    assert no_migrate == []
