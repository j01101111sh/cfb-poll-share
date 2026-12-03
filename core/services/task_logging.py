"""Log every task's start, finish, duration and failure with its task id.

The handlers are connected to the ``django.tasks`` signals in
``CoreConfig.ready``, so every task in every app is covered without opting in.
"""

import logging
from typing import Any

from django.tasks import TaskResult, TaskResultStatus

logger = logging.getLogger(__name__)


def log_task_started(
    sender: object, task_result: TaskResult[Any, Any], **kwargs: object
) -> None:
    """Log that a task started, with its id, name and queue."""
    logger.info(
        "Task started task_id=%s task=%s queue=%s",
        task_result.id,
        task_result.task.module_path,
        task_result.task.queue_name,
    )


def log_task_finished(
    sender: object, task_result: TaskResult[Any, Any], **kwargs: object
) -> None:
    """Log how a task ended and how long it ran, at ERROR level if it failed."""
    duration_ms: int | None = None
    if task_result.started_at is not None and task_result.finished_at is not None:
        elapsed = task_result.finished_at - task_result.started_at
        duration_ms = round(elapsed.total_seconds() * 1000)
    if task_result.status == TaskResultStatus.FAILED:
        error = (
            task_result.errors[-1].exception_class_path if task_result.errors else ""
        )
        # Django's own handler on the "django.tasks" logger records the traceback.
        logger.error(
            "Task failed task_id=%s task=%s duration_ms=%s error=%s",
            task_result.id,
            task_result.task.module_path,
            duration_ms,
            error,
        )
        return
    logger.info(
        "Task finished task_id=%s task=%s status=%s duration_ms=%s",
        task_result.id,
        task_result.task.module_path,
        task_result.status,
        duration_ms,
    )
