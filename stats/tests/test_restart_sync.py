"""Tests for unit-level sync progress and restarting a failed sync (#718)."""

from typing import Any

import pytest

from stats.models import SyncRun
from stats.services import manual_sync
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import SyncContext, SyncRegistry, SyncResult
from stats.services.sync_units import PartialSyncError, UnitProgress
from stats.tasks import restart_sync as restart_task
from stats.tests.factories import SyncRunFactory
from stats.tests.test_sync_framework import _factory

pytestmark = pytest.mark.django_db

UNITS = ("a", "b", "c")


def _unit_registry(attempts: list[str], failing: set[str]) -> SyncRegistry:
    """Register a ``loop`` resource that works through ``UNITS`` and a ``tail`` one."""
    reg = SyncRegistry()

    def loop(context: SyncContext) -> SyncResult:
        """Do each unit once, recording failures, then fail if any did."""
        for unit in UNITS:
            if context.units.is_done("loop", unit):
                continue
            attempts.append(unit)
            if unit in failing:
                context.units.mark_failed("loop", unit, "HTTP 400")
                continue
            context.units.mark_done("loop", unit)
        failed = context.units.failed("loop")
        if failed:
            raise PartialSyncError("loop", failed, len(UNITS))
        return SyncResult(rows_upserted=3)

    def tail(context: SyncContext) -> SyncResult:
        """Succeed without doing anything."""
        return SyncResult()

    reg.register("loop", loop, season_calls=3)
    reg.register("tail", tail, depends_on=["loop"], season_calls=2)
    return reg


def test_progress_records_done_and_failed_units() -> None:
    """Units are saved as they happen, and a later success clears a failure."""
    run = SyncRunFactory.create()
    progress = UnitProgress(run)
    progress.mark_failed("loop", "a", "HTTP 400")
    progress.mark_done("loop", "b")
    run.refresh_from_db()
    assert run.failed_units == {"loop": {"a": "HTTP 400"}}
    assert run.completed_units == {"loop": ["b"]}
    progress.mark_done("loop", "a")
    run.refresh_from_db()
    assert run.failed_units == {"loop": {}}
    assert UnitProgress(run).is_done("loop", "a")
    assert not UnitProgress(run).is_done("loop", "z")


def test_a_resume_redoes_only_the_failed_units() -> None:
    """The run after a partial failure skips finished units and retries the rest."""
    attempts: list[str] = []
    failing = {"b"}
    reg = _unit_registry(attempts, failing)
    first = run_sync(
        SyncRun.Kind.INCREMENTAL, 2025, sync_registry=reg, client_factory=_factory
    )
    assert first.status == SyncRun.Status.FAILED
    assert first.failed_resource == "loop"
    assert "1 of 3 units failed (b)" in first.error
    assert first.completed_units == {"loop": ["a", "c"]}
    assert first.failed_units == {"loop": {"b": "HTTP 400"}}
    attempts.clear()
    failing.clear()
    second = run_sync(
        SyncRun.Kind.INCREMENTAL, 2025, sync_registry=reg, client_factory=_factory
    )
    assert attempts == ["b"]
    assert second.status == SyncRun.Status.SUCCEEDED
    assert second.resumed_from == first
    assert second.failed_units == {}
    assert second.completed_resources == ["loop", "tail"]


def test_a_fresh_run_after_success_starts_every_unit_over() -> None:
    """Finished units carry over only from a failed run, never a succeeded one."""
    attempts: list[str] = []
    reg = _unit_registry(attempts, set())
    run_sync(SyncRun.Kind.INCREMENTAL, 2025, sync_registry=reg, client_factory=_factory)
    attempts.clear()
    again = run_sync(
        SyncRun.Kind.INCREMENTAL, 2025, sync_registry=reg, client_factory=_factory
    )
    assert attempts == list(UNITS)
    assert again.resumed_from is None


def test_the_run_remembers_which_resources_were_asked_for() -> None:
    """A partial pick is stored so a restart does not widen it."""
    reg = _unit_registry([], set())
    picked = run_sync(
        SyncRun.Kind.INCREMENTAL,
        2025,
        resources=["loop"],
        sync_registry=reg,
        client_factory=_factory,
    )
    everything = run_sync(
        SyncRun.Kind.FULL, 2025, sync_registry=reg, client_factory=_factory
    )
    assert picked.requested_resources == ["loop"]
    assert everything.requested_resources is None


def test_only_the_latest_failed_run_of_a_scope_is_restartable() -> None:
    """Succeeded, superseded, running and status runs offer no restart."""
    old = SyncRunFactory.create(status=SyncRun.Status.FAILED, season=2025)
    assert manual_sync.is_restartable(old)
    newer = SyncRunFactory.create(status=SyncRun.Status.FAILED, season=2025)
    assert not manual_sync.is_restartable(old)
    assert manual_sync.is_restartable(newer)
    assert not manual_sync.is_restartable(
        SyncRunFactory.create(status=SyncRun.Status.SUCCEEDED, season=2024)
    )
    assert not manual_sync.is_restartable(
        SyncRunFactory.create(status=SyncRun.Status.RUNNING, season=2023)
    )
    assert not manual_sync.is_restartable(
        SyncRunFactory.create(
            status=SyncRun.Status.FAILED, kind=SyncRun.Kind.STATUS, season=2022
        )
    )


def test_estimate_prices_only_the_unfinished_resources() -> None:
    """A restart is priced for what is left, plus the quota snapshot."""
    reg = _unit_registry([], set())
    run = SyncRunFactory.create(
        status=SyncRun.Status.FAILED,
        completed_resources=[],
        failed_resource="loop",
    )
    assert manual_sync.remaining_resources(run, reg) == ["loop", "tail"]
    full = manual_sync.estimate_restart(run, reg).calls
    run.completed_resources = ["loop"]
    assert manual_sync.remaining_resources(run, reg) == ["tail"]
    assert manual_sync.estimate_restart(run, reg).calls == full - 3


def test_remaining_resources_respects_the_original_pick() -> None:
    """A run asked for one resource restarts only that one."""
    reg = _unit_registry([], set())
    run = SyncRunFactory.create(
        status=SyncRun.Status.FAILED, requested_resources=["tail"]
    )
    assert manual_sync.remaining_resources(run, reg) == ["tail"]


def test_start_restart_enqueues_and_refuses_bad_cases(
    enqueued_tasks: list[Any],
) -> None:
    """Restart hands the run id to the worker; busy and stale runs are refused."""
    run = SyncRunFactory.create(status=SyncRun.Status.FAILED, season=2025)
    manual_sync.start_restart(run)
    assert enqueued_tasks[0].kwargs == {"run_id": run.pk}
    done = SyncRunFactory.create(status=SyncRun.Status.SUCCEEDED, season=2024)
    with pytest.raises(ValueError, match="cannot be restarted"):
        manual_sync.start_restart(done)
    SyncRunFactory.create(status=SyncRun.Status.RUNNING, season=2023)
    with pytest.raises(manual_sync.SyncBusyError):
        manual_sync.start_restart(run)
    assert len(enqueued_tasks) == 1


def test_task_resumes_with_the_runs_scope_and_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The task calls the orchestrator with the failed run's kind, scope and pick."""
    seen: list[tuple[Any, ...]] = []

    def fake(
        kind: SyncRun.Kind,
        season: int,
        week: int | None,
        *,
        resources: list[str] | None,
    ) -> None:
        """Record the call."""
        seen.append((kind, season, week, resources))

    monkeypatch.setattr(restart_task, "run_sync", fake)
    run = SyncRunFactory.create(
        status=SyncRun.Status.FAILED,
        kind=SyncRun.Kind.FULL,
        season=2024,
        week=3,
        requested_resources=["games"],
    )
    restart_task.restart_sync.call(run_id=run.pk)
    restart_task.restart_sync.call(run_id=run.pk + 99)  # a missing run is skipped
    assert seen == [(SyncRun.Kind.FULL, 2024, 3, ["games"])]
