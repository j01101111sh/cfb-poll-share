"""Tests for the sync registry, advisory lock, orchestrator and SyncRun ledger."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import pytest
from django.db import connection

from stats.models import ApiCallLog, SyncRun
from stats.services.cfbd_client import CfbdClient
from stats.services.sync_lock import SyncAlreadyRunningError, sync_lock
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import (
    GAMES,
    LINES,
    POLLS,
    STATS,
    TEAMS,
    SyncContext,
    SyncRegistry,
    SyncResult,
)
from stats.signals import sync_completed
from stats.tests.factories import SyncRunFactory

pytestmark = pytest.mark.django_db


class FakeClient:
    """Stands in for ``CfbdClient`` and records which run it was built for."""

    def __init__(self, run_id: int) -> None:
        """Remember the run id."""
        self.run_id = run_id

    def __enter__(self) -> FakeClient:
        """Enter the context."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Leave the context."""


def _factory(run_id: int) -> CfbdClient:
    """Build a fake client; typed as the real client for the orchestrator."""
    return FakeClient(run_id)  # ty: ignore[invalid-explicit-return]  # test double for CfbdClient


def _noop(
    rows: int = 1, weeks: frozenset[int] = frozenset()
) -> Callable[..., SyncResult]:
    """Return a resource sync that reports ``rows`` upserted rows."""

    def sync(context: SyncContext) -> SyncResult:
        """Report fixed results."""
        return SyncResult(rows_upserted=rows, weeks=weeks)

    return sync


def _full_registry(calls: list[str]) -> SyncRegistry:
    """Register the five resources in a scrambled order, each logging its name."""
    reg = SyncRegistry()

    def make(name: str) -> Callable[[SyncContext], SyncResult]:
        """Build a sync that appends ``name`` to ``calls``."""

        def sync(context: SyncContext) -> SyncResult:
            """Record the call and report one row in week 1."""
            calls.append(name)
            return SyncResult(rows_upserted=1, weeks=frozenset({1}))

        return sync

    reg.register(LINES, make(LINES), depends_on=[GAMES])
    reg.register(POLLS, make(POLLS), depends_on=[GAMES])
    reg.register(STATS, make(STATS), depends_on=[GAMES])
    reg.register(GAMES, make(GAMES), depends_on=[TEAMS])
    reg.register(TEAMS, make(TEAMS))
    return reg


def test_registry_orders_by_dependency() -> None:
    """Teams come first, then games, then the rest."""
    order = _full_registry([]).names()
    assert order[:2] == [TEAMS, GAMES]
    assert set(order[2:]) == {STATS, POLLS, LINES}


def test_registry_rejects_cycles_and_unknown_dependencies() -> None:
    """A cycle or a missing dependency is an error, not a silent skip."""
    cyclic = SyncRegistry()
    cyclic.register("a", _noop(), depends_on=["b"])
    cyclic.register("b", _noop(), depends_on=["a"])
    with pytest.raises(ValueError, match="cycle"):
        cyclic.names()

    dangling = SyncRegistry()
    dangling.register("a", _noop(), depends_on=["missing"])
    with pytest.raises(KeyError, match="missing"):
        dangling.names()


def test_registry_only_filters_and_rejects_unknown_names() -> None:
    """``only`` keeps dependency order and refuses names nobody registered."""
    reg = _full_registry([])
    assert reg.ordered([STATS, TEAMS]) == [TEAMS, STATS]
    with pytest.raises(KeyError, match="nope"):
        reg.ordered(["nope"])
    reg.unregister(LINES)
    assert LINES not in reg.names()


@contextmanager
def _other_session() -> Generator[Any]:
    """Yield a second database connection, standing in for another process."""
    other = connection.copy()
    try:
        yield other
    finally:
        other.close()


def test_lock_is_exclusive_across_sessions() -> None:
    """A second session cannot take the lock while the first holds it."""
    with sync_lock(), _other_session() as other, other.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [_key()])
        row = cursor.fetchone()
        assert row is not None
        assert row[0] is False
    # Released afterwards.
    with _other_session() as other, other.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [_key()])
        row = cursor.fetchone()
        assert row is not None
        assert row[0] is True


def _key() -> int:
    """Return the lock key the module uses."""
    from stats.services.sync_lock import SYNC_LOCK_KEY

    return SYNC_LOCK_KEY


def test_run_sync_refuses_when_another_sync_holds_the_lock() -> None:
    """A second sync fails at once and writes no run."""
    with _other_session() as other:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", [_key()])
        with pytest.raises(SyncAlreadyRunningError):
            run_sync(
                SyncRun.Kind.FULL,
                2026,
                sync_registry=_full_registry([]),
                client_factory=_factory,
            )
    assert not SyncRun.objects.exists()


def test_run_sync_runs_in_order_and_records_the_ledger(frozen_now: datetime) -> None:
    """A good run records scope, totals, resources and call count."""
    calls: list[str] = []
    reg = _full_registry(calls)

    def games_with_calls(context: SyncContext) -> SyncResult:
        """Log two CFBD calls against the run, as the real client would."""
        calls.append(GAMES)
        ApiCallLog.objects.create(
            requested_at=frozen_now,
            endpoint="/games",
            outcome=ApiCallLog.Outcome.OK,
            duration_ms=1,
            sync_run=context.run,
        )
        ApiCallLog.objects.create(
            requested_at=frozen_now,
            endpoint="/games",
            outcome=ApiCallLog.Outcome.OK,
            duration_ms=1,
            sync_run=context.run,
        )
        return SyncResult(rows_upserted=10, weeks=frozenset({2, 3}))

    reg.register(GAMES, games_with_calls, depends_on=[TEAMS])

    run = run_sync(
        SyncRun.Kind.INCREMENTAL, 2026, 3, sync_registry=reg, client_factory=_factory
    )

    assert calls[:2] == [TEAMS, GAMES]
    assert run.status == SyncRun.Status.SUCCEEDED
    assert (run.kind, run.season, run.week) == ("incremental", 2026, 3)
    assert run.started_at == frozen_now
    assert run.finished_at == frozen_now
    assert run.calls_used == 2
    assert run.rows_upserted == 1 + 10 + 3
    assert run.weeks_touched == [1, 2, 3]
    assert run.error == ""
    assert run.failed_resource == ""
    assert len(run.completed_resources) == 5
    run.refresh_from_db()
    assert run.calls_used == 2


def test_failed_run_resumes_from_the_failed_resource() -> None:
    """The next run skips finished resources and retries the one that failed."""
    calls: list[str] = []
    reg = _full_registry(calls)
    attempts = {"n": 0}

    def flaky_stats(context: SyncContext) -> SyncResult:
        """Fail the first time, succeed the second."""
        calls.append(STATS)
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("boom")
        return SyncResult(rows_upserted=5, weeks=frozenset({1}))

    reg.register(STATS, flaky_stats, depends_on=[GAMES])

    first = run_sync(
        SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory
    )
    assert first.status == SyncRun.Status.FAILED
    assert first.failed_resource == STATS
    assert first.error == "RuntimeError: boom"
    assert TEAMS in first.completed_resources
    assert STATS not in first.completed_resources
    ran_first = list(calls)
    calls.clear()

    second = run_sync(
        SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory
    )

    assert second.resumed_from == first
    assert second.status == SyncRun.Status.SUCCEEDED
    assert TEAMS not in calls
    assert GAMES not in calls
    assert STATS in calls
    assert TEAMS in ran_first
    # Rows from the failed run's finished resources carry over in the count.
    assert set(second.completed_resources) == {TEAMS, GAMES, STATS, POLLS, LINES}


def test_a_new_run_after_success_starts_fresh() -> None:
    """Only a failed run is resumed; after a success everything runs again."""
    calls: list[str] = []
    reg = _full_registry(calls)
    run_sync(SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory)
    calls.clear()
    run = run_sync(SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory)
    assert run.resumed_from is None
    assert len(calls) == 5


def test_resume_is_scoped_to_kind_season_and_week() -> None:
    """A failure in one scope never makes another scope skip work."""
    SyncRunFactory.create(
        kind=SyncRun.Kind.FULL,
        season=2025,
        status=SyncRun.Status.FAILED,
        completed_resources=[TEAMS, GAMES],
    )
    calls: list[str] = []
    run = run_sync(
        SyncRun.Kind.FULL,
        2026,
        sync_registry=_full_registry(calls),
        client_factory=_factory,
    )
    assert run.resumed_from is None
    assert TEAMS in calls


def test_stale_running_rows_are_failed_and_resumed() -> None:
    """A run left ``running`` by a dead process is closed, then resumed."""
    stale = SyncRunFactory.create(
        status=SyncRun.Status.RUNNING,
        finished_at=None,
        completed_resources=[TEAMS],
    )
    calls: list[str] = []
    run = run_sync(
        SyncRun.Kind.FULL,
        2026,
        sync_registry=_full_registry(calls),
        client_factory=_factory,
    )
    stale.refresh_from_db()
    assert stale.status == SyncRun.Status.FAILED
    assert "Interrupted" in stale.error
    assert run.resumed_from == stale
    assert TEAMS not in calls


def test_client_errors_fail_the_run_without_raising() -> None:
    """A missing key or spent quota is recorded like any other failure."""

    def broken_factory(run_id: int) -> CfbdClient:
        """Fail as ``build_client`` does without a key."""
        raise RuntimeError("no key")

    run = run_sync(
        SyncRun.Kind.FULL,
        2026,
        sync_registry=_full_registry([]),
        client_factory=broken_factory,
    )
    assert run.status == SyncRun.Status.FAILED
    assert run.error == "RuntimeError: no key"
    assert run.finished_at is not None


def test_resources_argument_limits_the_run() -> None:
    """Only the named resources run."""
    calls: list[str] = []
    run = run_sync(
        SyncRun.Kind.BACKFILL,
        2026,
        resources=[TEAMS],
        sync_registry=_full_registry(calls),
        client_factory=_factory,
    )
    assert calls == [TEAMS]
    assert run.status == SyncRun.Status.SUCCEEDED


def test_sync_completed_is_sent_once_on_success_with_season_and_weeks() -> None:
    """Listeners get the season and the weeks touched."""
    received: list[dict[str, object]] = []

    def receiver(sender: object, **kwargs: object) -> None:
        """Collect the signal's arguments."""
        received.append(kwargs)

    sync_completed.connect(receiver, weak=False)
    try:
        run = run_sync(
            SyncRun.Kind.FULL,
            2026,
            sync_registry=_full_registry([]),
            client_factory=_factory,
        )
    finally:
        sync_completed.disconnect(receiver)

    assert len(received) == 1
    assert received[0]["season"] == 2026
    assert received[0]["weeks"] == [1]
    assert received[0]["run"] == run


def test_sync_completed_is_not_sent_on_failure() -> None:
    """A failed run announces nothing."""
    received: list[object] = []

    def receiver(sender: object, **kwargs: object) -> None:
        """Collect any call."""
        received.append(kwargs)

    reg = _full_registry([])

    def fail(context: SyncContext) -> SyncResult:
        """Always fail."""
        raise RuntimeError("x")

    reg.register(TEAMS, fail)
    sync_completed.connect(receiver, weak=False)
    try:
        run_sync(SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory)
    finally:
        sync_completed.disconnect(receiver)
    assert received == []


def test_a_failing_receiver_does_not_fail_the_run() -> None:
    """The ledger says succeeded even if a listener raises."""

    def receiver(sender: object, **kwargs: object) -> None:
        """Raise."""
        raise RuntimeError("listener bug")

    sync_completed.connect(receiver, weak=False)
    try:
        run = run_sync(
            SyncRun.Kind.FULL,
            2026,
            sync_registry=_full_registry([]),
            client_factory=_factory,
        )
    finally:
        sync_completed.disconnect(receiver)
    assert run.status == SyncRun.Status.SUCCEEDED


def test_deleting_a_run_keeps_its_call_log_rows(frozen_now: datetime) -> None:
    """Quota accounting survives pruning the ledger."""
    run = SyncRunFactory.create()
    ApiCallLog.objects.create(
        requested_at=frozen_now,
        endpoint="/games",
        outcome=ApiCallLog.Outcome.OK,
        duration_ms=1,
        sync_run=run,
    )
    run.delete()
    assert ApiCallLog.objects.get().sync_run is None


def test_sync_run_str_names_scope_and_status() -> None:
    """The string form is readable in the admin and logs."""
    assert str(SyncRunFactory.build(week=4)) == "full sync 2026 week 4 (succeeded)"


def test_registry_sums_season_calls() -> None:
    """Each resource declares its full-season calls; the registry totals them."""
    fake = SyncRegistry()
    fake.register(TEAMS, _noop(), season_calls=2)
    fake.register(GAMES, _noop(), depends_on=[TEAMS])
    assert fake.season_calls() == 3
