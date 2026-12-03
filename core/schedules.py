"""Recurring jobs owned by the core app.

Other apps declare theirs the same way, in their own ``schedules`` module.
"""

from datetime import time, timedelta

from django.conf import settings

from core.services.schedules import Daily, Every, RecurringJob
from core.tasks.fail_stale_tasks import fail_stale_tasks
from core.tasks.prune_task_results import prune_task_results
from core.tasks.worker_heartbeat import worker_heartbeat

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="core.worker_heartbeat",
        task=worker_heartbeat,
        schedule=Every(timedelta(seconds=settings.WORKER_HEARTBEAT_SECONDS)),
    ),
    RecurringJob(
        name="core.fail_stale_tasks",
        task=fail_stale_tasks,
        schedule=Every(timedelta(minutes=5)),
    ),
    RecurringJob(
        name="core.prune_task_results",
        task=prune_task_results,
        # A quiet hour for US college football, outside any sync window.
        schedule=Daily(time(9, 0), "UTC"),
    ),
)
