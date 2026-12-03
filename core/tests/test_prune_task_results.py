"""Tests for the nightly prune of old task results."""

from datetime import UTC, datetime, timedelta

import pytest
from django.tasks import TaskResultStatus
from django.test import override_settings
from django_tasks_db.models import DBTaskResult

from core.tasks.prune_task_results import prune_task_results
from core.tests.support.task_backends import (
    DATABASE_TASKS,
    AnyDBTaskResult,
    make_db_task_result,
)

pytestmark = pytest.mark.django_db


def _finished(
    status: TaskResultStatus, days_ago: int, queue_name: str
) -> AnyDBTaskResult:
    """Insert a finished result from ``days_ago`` days back."""
    when = datetime.now(UTC) - timedelta(days=days_ago)
    return make_db_task_result(
        status=status, started_at=when, finished_at=when, queue_name=queue_name
    )


@override_settings(
    TASKS=DATABASE_TASKS,
    TASK_RESULTS_KEEP_DAYS=14,
    TASK_FAILED_RESULTS_KEEP_DAYS=30,
)
def test_prune_keeps_failures_longer_than_successes_on_every_queue() -> None:
    """Successes go after 14 days and failures after 30, whatever the queue."""
    old_success = _finished(TaskResultStatus.SUCCESSFUL, 15, "sync")
    new_success = _finished(TaskResultStatus.SUCCESSFUL, 13, "default")
    mid_failure = _finished(TaskResultStatus.FAILED, 20, "locks")
    old_failure = _finished(TaskResultStatus.FAILED, 31, "default")
    waiting = make_db_task_result(status=TaskResultStatus.READY)

    prune_task_results.call()

    remaining = set(DBTaskResult.objects.values_list("id", flat=True))
    assert remaining == {new_success.id, mid_failure.id, waiting.id}
    assert old_success.id not in remaining
    assert old_failure.id not in remaining
