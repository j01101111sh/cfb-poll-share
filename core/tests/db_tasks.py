"""Helpers for tests that need the real django-tasks-db backend."""

from datetime import datetime

from django.conf import settings
from django.tasks import TaskResultStatus
from django_tasks_db.models import DBTaskResult

# django-tasks-db types its model by the task's parameters and return value.
type AnyDBTaskResult = DBTaskResult[..., object]

# TASKS for tests that exercise the database backend rather than DummyBackend.
DATABASE_TASKS = {
    "default": {
        "BACKEND": "django_tasks_db.DatabaseBackend",
        "QUEUES": settings.TASK_QUEUES,
    },
}

IMMEDIATE_TASKS = {
    "default": {
        "BACKEND": "django.tasks.backends.immediate.ImmediateBackend",
        "QUEUES": settings.TASK_QUEUES,
    },
}


def make_db_task_result(
    *,
    status: TaskResultStatus,
    queue_name: str = "default",
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    task_path: str = "core.tests.sample_tasks.noop",
) -> AnyDBTaskResult:
    """Insert a task result row directly, as a worker would have left it."""
    return DBTaskResult.objects.create(
        status=status,
        queue_name=queue_name,
        started_at=started_at,
        finished_at=finished_at,
        task_path=task_path,
        backend_name="default",
        args_kwargs={"args": [], "kwargs": {}},
        worker_ids=["worker-1"] if started_at is not None else [],
    )
