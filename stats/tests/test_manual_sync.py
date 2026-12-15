"""Tests for manual syncs, cancelling, and the stop-between-resources check."""

from typing import Any

import pytest

from stats.models import SyncRun
from stats.services import manual_sync
from stats.services.sync_orchestrator import CANCELLED_ERROR, run_sync
from stats.services.sync_registry import SyncContext, SyncRegistry, SyncResult
from stats.tasks import manual_sync as manual_sync_task
from stats.tests.factories import SyncRunFactory
from stats.tests.test_sync_framework import _factory

pytestmark = pytest.mark.django_db


def _ok(context: SyncContext) -> SyncResult:
    """Succeed without doing anything."""
    return SyncResult()


def _cancel_self(context: SyncContext) -> SyncResult:
    """Behave as if staff pressed cancel while this resource was running."""
    manual_sync.request_cancel()
    return SyncResult(rows_upserted=1)


def test_cancel_stops_before_the_next_resource_and_resumes() -> None:
    """A cancelled run keeps what finished, names no failed resource and resumes."""
    reg = SyncRegistry()
    reg.register("teams", _cancel_self)
    reg.register("games", _ok, depends_on=["teams"])
    run = run_sync(
        SyncRun.Kind.INCREMENTAL, 2025, sync_registry=reg, client_factory=_factory
    )
    run.refresh_from_db()
    assert run.status == SyncRun.Status.FAILED
    assert run.error == CANCELLED_ERROR
    assert run.completed_resources == ["teams"]
    assert run.failed_resource == ""
    assert run.cancel_requested  # the run's own saves did not erase the request
    again = run_sync(
        SyncRun.Kind.INCREMENTAL, 2025, sync_registry=reg, client_factory=_factory
    )
    assert again.status == SyncRun.Status.SUCCEEDED
    assert again.completed_resources == ["teams", "games"]
    assert not again.cancel_requested


def test_request_cancel_counts_only_running_runs() -> None:
    """Finished runs are untouched and an idle system reports zero."""
    assert manual_sync.request_cancel() == 0
    SyncRunFactory.create()
    running = SyncRunFactory.create(status=SyncRun.Status.RUNNING)
    assert manual_sync.request_cancel() == 1
    running.refresh_from_db()
    assert running.cancel_requested
    assert SyncRun.objects.filter(cancel_requested=True).count() == 1


def test_estimate_adds_the_snapshot_and_checks_the_reserve() -> None:
    """The estimate is every resource's season calls plus one snapshot."""
    reg = SyncRegistry()
    reg.register("teams", _ok, season_calls=3)
    reg.register("games", _ok, season_calls=2)
    estimate = manual_sync.estimate_manual_sync(2025, 4, reg)
    assert estimate.calls == 6
    assert estimate.week == 4
    assert estimate.fits
    assert estimate.spendable == 950


def test_start_manual_sync_enqueues(enqueued_tasks: list[Any]) -> None:
    """Starting hands the season and week to the worker."""
    manual_sync.start_manual_sync(2025, 3)
    assert enqueued_tasks[0].args == []
    assert enqueued_tasks[0].kwargs == {"season": 2025, "week": 3}


def test_start_backfill_enqueues_and_refuses_when_busy(
    enqueued_tasks: list[Any],
) -> None:
    """A backfill is enqueued with JSON arguments, but not while a run is going."""
    manual_sync.start_backfill([2024, 2023], ["teams"])
    assert enqueued_tasks[0].kwargs == {"seasons": [2024, 2023], "resources": ["teams"]}
    SyncRunFactory.create(status=SyncRun.Status.RUNNING)
    with pytest.raises(manual_sync.SyncBusyError):
        manual_sync.start_backfill([2022], None)
    with pytest.raises(manual_sync.SyncBusyError):
        manual_sync.start_manual_sync(2025, None)
    assert len(enqueued_tasks) == 1


def test_task_runs_an_incremental_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """The task runs the orchestrator as an incremental sync of the scope."""
    calls: list[tuple[SyncRun.Kind, int, int | None]] = []

    def fake(kind: SyncRun.Kind, season: int, week: int | None) -> None:
        """Record the call."""
        calls.append((kind, season, week))

    monkeypatch.setattr(manual_sync_task, "run_sync", fake)
    manual_sync_task.run_manual_sync.call(season=2025, week=2)
    assert calls == [(SyncRun.Kind.INCREMENTAL, 2025, 2)]


def test_estimate_uses_a_resources_own_pricing() -> None:
    """A resource with an ``estimate`` is priced for the season and week asked."""
    reg = SyncRegistry()
    reg.register("fixed", _ok, season_calls=3)
    reg.register(
        "priced", _ok, season_calls=0, estimate=lambda s, w: s - 2020 + (w or 0)
    )
    estimate = manual_sync.estimate_manual_sync(2025, 2, reg)
    assert estimate.calls == 3 + 7 + 1
