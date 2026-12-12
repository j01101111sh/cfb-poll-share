"""Mark tasks left RUNNING by a dead worker as FAILED.

django-tasks-db never reclaims a row whose worker was killed mid-task (SIGKILL,
out of memory, power loss), so the row would stay RUNNING forever. This is one
of the two places allowed to use django-tasks-db models directly (ADR 0003).
"""

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta

from django.db.models import Q
from django.tasks import TaskResultStatus
from django.urls import reverse
from django_tasks_db.models import DBTaskResult

from accounts.models import NotificationKind
from accounts.services.notifications import notify_staff

logger = logging.getLogger(__name__)

# Recorded as the failure's exception class, so the admin shows why it failed.
WORKER_LOST = "core.services.stale_tasks.WorkerLost"


def stale_running_filter(
    now: datetime, timeouts: Mapping[str, timedelta], default_queue: str
) -> Q:
    """Build a filter for RUNNING rows older than their queue's timeout.

    Queues without their own timeout use the ``default_queue`` timeout.
    """
    default_timeout = timeouts[default_queue]
    stale = Q(
        ~Q(queue_name__in=list(timeouts)),
        started_at__lt=now - default_timeout,
    )
    for queue_name, timeout in timeouts.items():
        stale |= Q(queue_name=queue_name, started_at__lt=now - timeout)
    return Q(stale, status=TaskResultStatus.RUNNING)


def fail_stale_running_tasks(
    now: datetime,
    timeouts: Mapping[str, timedelta],
    default_queue: str = "default",
) -> list[str]:
    """Mark RUNNING tasks older than their queue's timeout as FAILED.

    Returns:
        The ids of the tasks marked failed.
    """
    stale = DBTaskResult.objects.filter(
        stale_running_filter(now, timeouts, default_queue)
    )
    found = list(stale.values_list("id", "task_path", "queue_name", "started_at"))
    failed: list[str] = []
    for task_id, task_path, queue_name, started_at in found:
        # The status filter makes this a no-op if the task finished meanwhile.
        updated = DBTaskResult.objects.filter(
            id=task_id, status=TaskResultStatus.RUNNING
        ).update(
            status=TaskResultStatus.FAILED,
            finished_at=now,
            exception_class_path=WORKER_LOST,
            traceback=(
                f"Still running at {now.isoformat()}, started at "
                f"{started_at.isoformat()}; its worker is presumed dead."
            ),
        )
        if updated:
            failed.append(str(task_id))
            logger.warning(
                "Marked stale task failed task_id=%s path=%s queue=%s started_at=%s",
                task_id,
                task_path,
                queue_name,
                started_at.isoformat(),
            )
    if failed:
        notify_staff(
            NotificationKind.STALE_TASKS,
            title=f"{len(failed)} stuck task{'s' * (len(failed) != 1)} marked failed",
            body="A worker likely died while running them. Check the operations page.",
            link=reverse("core:ops-dashboard"),
        )
    return failed
