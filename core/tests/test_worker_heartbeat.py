"""Tests for worker heartbeats, which readiness checks (E2-04) will read."""

from datetime import UTC, datetime, timedelta

import pytest
from django.tasks import TaskContext, TaskResult, TaskResultStatus

from core.models import WorkerHeartbeat
from core.services.heartbeat import last_heartbeat_at, record_heartbeat
from core.tasks.worker_heartbeat import worker_heartbeat

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 3, 6, 15, tzinfo=UTC)


def _context(worker_ids: list[str]) -> TaskContext:
    """Build the context a worker passes to a task it runs."""
    result: TaskResult[[], None] = TaskResult(
        task=worker_heartbeat,
        id="test-id",
        status=TaskResultStatus.RUNNING,
        enqueued_at=NOW,
        started_at=NOW,
        finished_at=None,
        last_attempted_at=NOW,
        args=[],
        kwargs={},
        backend="default",
        errors=[],
        worker_ids=worker_ids,
    )
    return TaskContext(task_result=result)


def test_last_heartbeat_is_none_before_any_worker_ran() -> None:
    """With no heartbeat recorded, readiness has nothing to report."""
    assert last_heartbeat_at() is None


def test_record_heartbeat_keeps_one_row_per_worker() -> None:
    """Repeated heartbeats update the worker's row instead of adding rows."""
    record_heartbeat("worker-1", NOW)
    record_heartbeat("worker-1", NOW + timedelta(minutes=1))
    assert WorkerHeartbeat.objects.get().last_run_at == NOW + timedelta(minutes=1)


def test_last_heartbeat_is_the_newest_from_any_worker() -> None:
    """With several workers, the newest heartbeat wins."""
    record_heartbeat("worker-1", NOW)
    record_heartbeat("worker-2", NOW + timedelta(seconds=30))
    assert last_heartbeat_at() == NOW + timedelta(seconds=30)


def test_heartbeat_task_records_the_worker_running_it() -> None:
    """The task stores a heartbeat under the id of the worker that ran it."""
    worker_heartbeat.func(_context(["first-try", "web-1"]))
    heartbeat = WorkerHeartbeat.objects.get()
    assert heartbeat.worker_id == "web-1"
    assert heartbeat.last_run_at > NOW


def test_heartbeat_task_without_worker_id_still_records() -> None:
    """A backend that reports no worker id still leaves a heartbeat."""
    worker_heartbeat.func(_context([]))
    assert WorkerHeartbeat.objects.get().worker_id == "unknown"
