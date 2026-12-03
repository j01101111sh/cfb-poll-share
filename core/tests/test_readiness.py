"""Tests for the readiness checks behind ``/readyz``."""

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from django.core.cache import cache
from django.db import OperationalError
from pytest_django.fixtures import Settings

from core.services import readiness
from core.services.readiness import (
    DATABASE_SKIPPED_REASON,
    CheckResult,
    check_cache,
    check_database,
    check_migrations,
    check_worker_heartbeat,
    run_readiness_checks,
    unapplied_migration_count,
)
from core.tests.factories import WorkerHeartbeatFactory

MAX_AGE = 180


def _raise(exc: Exception) -> Callable[..., object]:
    """Return a callable that raises ``exc`` whatever it is called with."""

    def raiser(*args: object, **kwargs: object) -> object:
        """Raise the captured exception."""
        raise exc

    return raiser


class _BrokenConnection:
    """Stands in for ``django.db.connection`` when the database is down."""

    def cursor(self) -> object:
        """Fail as psycopg does when the server is unreachable."""
        raise OperationalError("connection refused to db.internal")


@pytest.mark.django_db
def test_database_check_passes_against_the_test_database() -> None:
    """A reachable database passes."""
    assert check_database() == CheckResult("database", ok=True)


def test_database_check_fails_with_a_public_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A database error fails the check and logs it, without leaking details."""
    monkeypatch.setattr(readiness, "connection", _BrokenConnection())
    result = check_database()
    assert result == CheckResult("database", ok=False, reason="database is unreachable")
    assert "db.internal" not in (result.reason or "")
    assert "database check failed" in caplog.text


def test_cache_check_passes_with_a_working_cache() -> None:
    """The value written to the cache comes back."""
    assert check_cache() == CheckResult("cache", ok=True)


def test_cache_check_fails_when_the_cache_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A client error from the cache backend fails the check."""
    monkeypatch.setattr(cache, "set", _raise(ConnectionError("redis down")))
    assert check_cache() == CheckResult(
        "cache", ok=False, reason="cache is unreachable"
    )


def test_cache_check_fails_when_the_value_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cache that silently drops writes (full, or misconfigured) fails."""
    monkeypatch.setattr(cache, "get", lambda *args, **kwargs: None)
    result = check_cache()
    assert result == CheckResult("cache", ok=False, reason="cache did not keep a value")


@pytest.mark.django_db
def test_test_database_has_no_unapplied_migrations() -> None:
    """The real migration plan is empty once ``migrate`` has run."""
    assert unapplied_migration_count() == 0
    assert check_migrations() == CheckResult("migrations", ok=True)


def test_migration_check_fails_while_migrations_are_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pending migrations, for example mid-deploy, fail the check."""
    monkeypatch.setattr(readiness, "unapplied_migration_count", lambda: 2)
    assert check_migrations() == CheckResult(
        "migrations", ok=False, reason="2 unapplied migration(s)"
    )


def test_migration_check_fails_when_the_table_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A database error while reading migrations fails the check."""
    monkeypatch.setattr(
        readiness, "unapplied_migration_count", _raise(OperationalError("boom"))
    )
    result = check_migrations()
    assert not result.ok
    assert result.reason == "could not read applied migrations"


@pytest.mark.django_db
def test_heartbeat_check_fails_before_any_worker_ran(frozen_now: datetime) -> None:
    """A fresh install with no worker yet is not ready."""
    assert check_worker_heartbeat(frozen_now, MAX_AGE) == CheckResult(
        "worker", ok=False, reason="no worker heartbeat yet"
    )


@pytest.mark.django_db
def test_heartbeat_check_passes_at_exactly_the_limit(frozen_now: datetime) -> None:
    """A heartbeat exactly ``max_age`` seconds old still counts."""
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(seconds=MAX_AGE))
    assert check_worker_heartbeat(frozen_now, MAX_AGE).ok


@pytest.mark.django_db
def test_heartbeat_check_fails_once_the_heartbeat_is_stale(
    frozen_now: datetime,
) -> None:
    """One second past the limit, the worker is reported as down."""
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(seconds=MAX_AGE + 1))
    assert check_worker_heartbeat(frozen_now, MAX_AGE) == CheckResult(
        "worker", ok=False, reason="last worker heartbeat 181 s ago (limit 180 s)"
    )


@pytest.mark.django_db
def test_heartbeat_check_uses_the_newest_worker(frozen_now: datetime) -> None:
    """One live worker is enough, even if another one died."""
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(hours=1))
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(seconds=30))
    assert check_worker_heartbeat(frozen_now, MAX_AGE).ok


def test_heartbeat_check_fails_when_heartbeats_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, frozen_now: datetime
) -> None:
    """A database error while reading heartbeats fails the check."""
    monkeypatch.setattr(readiness, "last_heartbeat_at", _raise(OperationalError("x")))
    result = check_worker_heartbeat(frozen_now, MAX_AGE)
    assert result == CheckResult("worker", ok=False, reason="could not read heartbeats")


@pytest.mark.django_db
def test_all_checks_pass_with_a_live_worker(frozen_now: datetime) -> None:
    """With every dependency up, every check passes, in a stable order."""
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(seconds=10))
    results = run_readiness_checks()
    assert [r.name for r in results] == ["database", "cache", "migrations", "worker"]
    assert all(r.ok for r in results)


@pytest.mark.django_db
def test_heartbeat_limit_comes_from_settings(
    frozen_now: datetime, settings: Settings
) -> None:
    """``WORKER_HEARTBEAT_MAX_AGE_SECONDS`` sets how old a heartbeat may be."""
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(seconds=60))
    settings.WORKER_HEARTBEAT_MAX_AGE_SECONDS = 30
    worker = run_readiness_checks()[-1]
    assert not worker.ok


def test_database_outage_skips_the_checks_that_need_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the database down, migrations and heartbeat are not even tried."""
    monkeypatch.setattr(readiness, "connection", _BrokenConnection())
    monkeypatch.setattr(
        readiness, "unapplied_migration_count", _raise(AssertionError("ran"))
    )
    monkeypatch.setattr(readiness, "last_heartbeat_at", _raise(AssertionError("ran")))
    by_name = {r.name: r for r in run_readiness_checks()}
    assert not by_name["database"].ok
    assert by_name["cache"].ok
    assert by_name["migrations"].reason == DATABASE_SKIPPED_REASON
    assert by_name["worker"].reason == DATABASE_SKIPPED_REASON
