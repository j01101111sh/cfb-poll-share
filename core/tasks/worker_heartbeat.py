"""Task that records that a worker is alive and running tasks."""

from django.tasks import TaskContext, task
from django.utils import timezone

from core.services.heartbeat import record_heartbeat


@task(takes_context=True)
def worker_heartbeat(context: TaskContext) -> None:
    """Record the current time against the worker that runs this task."""
    worker_ids = context.task_result.worker_ids
    worker_id = worker_ids[-1] if worker_ids else "unknown"
    record_heartbeat(worker_id, timezone.now())
