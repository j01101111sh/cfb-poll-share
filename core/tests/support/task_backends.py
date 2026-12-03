"""Helpers for the task backends that tests run on.

Typed through the local ``django.tasks`` stubs in ``typings/`` (see ADR 0003).
"""

from datetime import datetime
from typing import Any

from django.conf import settings
from django.tasks import TaskResult, TaskResultStatus, task_backends
from django.tasks.backends.base import BaseTaskBackend
from django.tasks.backends.dummy import DummyBackend
from django.tasks.backends.immediate import ImmediateBackend
from django_tasks_db.models import DBTaskResult

IMMEDIATE_BACKEND = "django.tasks.backends.immediate.ImmediateBackend"
DUMMY_BACKEND = "django.tasks.backends.dummy.DummyBackend"
DATABASE_BACKEND = "django_tasks_db.DatabaseBackend"

# TASKS for tests that exercise django-tasks-db itself (scheduler, reaper, prune).
DATABASE_TASKS = {
    "default": {"BACKEND": DATABASE_BACKEND, "QUEUES": settings.TASK_QUEUES},
}

# django-tasks-db types its model by the task's parameters and return value.
type AnyDBTaskResult = DBTaskResult[..., object]


def default_backend() -> BaseTaskBackend:
    """Return the backend that ``TASKS["default"]`` configures right now."""
    return task_backends["default"]


def is_immediate(backend: object) -> bool:
    """Return whether ``backend`` runs tasks as soon as they are enqueued."""
    return isinstance(backend, ImmediateBackend)


def dummy_results(backend: object) -> list[TaskResult[..., Any]]:
    """Return the live list of results a ``DummyBackend`` has recorded.

    Raises:
        TypeError: If ``backend`` is not a ``DummyBackend``.
    """
    if not isinstance(backend, DummyBackend):
        msg = f"Expected DummyBackend, got {type(backend).__name__}."
        raise TypeError(msg)
    return backend.results


def make_db_task_result(
    *,
    status: TaskResultStatus,
    queue_name: str = "default",
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    task_path: str = "core.tests.support.sample_tasks.noop",
) -> AnyDBTaskResult:
    """Insert a django-tasks-db row directly, as a worker would have left it."""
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
