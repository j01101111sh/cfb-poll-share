"""Tests for failing tasks that a dead worker left RUNNING."""

from datetime import UTC, datetime, timedelta

import pytest
from django.tasks import TaskResultStatus
from django.test import override_settings

from accounts.models import Notification, NotificationKind
from accounts.tests.factories import UserFactory
from core.services.stale_tasks import WORKER_LOST, fail_stale_running_tasks
from core.tasks.fail_stale_tasks import fail_stale_tasks
from core.tests.support.task_backends import AnyDBTaskResult, make_db_task_result

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 3, 6, 15, tzinfo=UTC)
TIMEOUTS = {"default": timedelta(minutes=30), "sync": timedelta(hours=3)}


def _status(row: AnyDBTaskResult) -> str:
    """Reload ``row`` and return its status."""
    row.refresh_from_db()
    return row.status


def test_running_task_past_its_queue_timeout_is_failed() -> None:
    """A task running longer than its queue allows is marked failed with a reason."""
    stale = make_db_task_result(
        status=TaskResultStatus.RUNNING, started_at=NOW - timedelta(minutes=31)
    )

    assert fail_stale_running_tasks(NOW, TIMEOUTS) == [str(stale.id)]

    stale.refresh_from_db()
    assert stale.status == TaskResultStatus.FAILED
    assert stale.finished_at == NOW
    assert stale.exception_class_path == WORKER_LOST
    assert "presumed dead" in stale.traceback


def test_each_queue_uses_its_own_timeout() -> None:
    """A sync task gets three hours; a default task only thirty minutes."""
    started = NOW - timedelta(hours=1)
    default_row = make_db_task_result(
        status=TaskResultStatus.RUNNING, started_at=started
    )
    sync_row = make_db_task_result(
        status=TaskResultStatus.RUNNING, started_at=started, queue_name="sync"
    )

    fail_stale_running_tasks(NOW, TIMEOUTS)

    assert _status(default_row) == TaskResultStatus.FAILED
    assert _status(sync_row) == TaskResultStatus.RUNNING


def test_queue_without_a_timeout_uses_the_default_queue_timeout() -> None:
    """A queue missing from the timeouts falls back to the default queue's."""
    row = make_db_task_result(
        status=TaskResultStatus.RUNNING,
        started_at=NOW - timedelta(minutes=31),
        queue_name="locks",
    )
    fail_stale_running_tasks(NOW, TIMEOUTS)
    assert _status(row) == TaskResultStatus.FAILED


def test_recent_and_finished_tasks_are_left_alone() -> None:
    """Only RUNNING rows past their timeout change."""
    recent = make_db_task_result(
        status=TaskResultStatus.RUNNING, started_at=NOW - timedelta(minutes=5)
    )
    done = make_db_task_result(
        status=TaskResultStatus.SUCCESSFUL,
        started_at=NOW - timedelta(days=1),
        finished_at=NOW - timedelta(days=1),
    )
    waiting = make_db_task_result(status=TaskResultStatus.READY)

    assert fail_stale_running_tasks(NOW, TIMEOUTS) == []
    assert _status(recent) == TaskResultStatus.RUNNING
    assert _status(done) == TaskResultStatus.SUCCESSFUL
    assert _status(waiting) == TaskResultStatus.READY


def test_fail_stale_tasks_task_reads_timeouts_from_settings() -> None:
    """The scheduled task applies ``TASK_RUNNING_TIMEOUT_MINUTES``."""
    old = make_db_task_result(
        status=TaskResultStatus.RUNNING,
        started_at=datetime.now(UTC) - timedelta(minutes=11),
    )
    with override_settings(
        TASK_RUNNING_TIMEOUT_MINUTES={"default": 10, "sync": 180, "locks": 15}
    ):
        assert fail_stale_tasks.call() == 1
    assert _status(old) == TaskResultStatus.FAILED


def test_failing_stale_tasks_alerts_staff() -> None:
    """Staff are told when a dead worker's tasks are marked failed."""
    staff = UserFactory.create(staff=True)
    make_db_task_result(
        status=TaskResultStatus.RUNNING, started_at=NOW - timedelta(minutes=31)
    )
    fail_stale_running_tasks(NOW, TIMEOUTS)
    note = Notification.objects.get()
    assert (note.recipient, note.kind) == (staff, NotificationKind.STALE_TASKS)
