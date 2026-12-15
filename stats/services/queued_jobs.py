"""Sync jobs that were enqueued but that no worker has picked up yet.

A ``SyncRun`` row only exists once a worker starts the task, so a job that is
still waiting is visible only in the ``django_tasks_db`` table. This module
reads that table (never CFBD) and describes each waiting sync job.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from django.tasks import TaskResultStatus
from django_tasks_db.models import DBTaskResult

logger = logging.getLogger(__name__)

# Task path -> label for the jobs staff start from the ops page.
SYNC_TASK_LABELS: Final[dict[str, str]] = {
    "stats.tasks.manual_sync.run_manual_sync": "Sync",
    "stats.tasks.backfill.run_backfill": "Backfill",
    "stats.tasks.restart_sync.restart_sync": "Restart",
}


@dataclass(frozen=True, slots=True)
class QueuedJob:
    """One waiting sync job."""

    position: int
    kind: str
    scope: str
    enqueued_at: datetime


def _scope(task_path: str, kwargs: dict[str, object]) -> str:
    """Describe what a job covers from its task arguments."""
    if task_path.endswith("run_manual_sync"):
        week = kwargs.get("week")
        return f"season {kwargs.get('season')}" + (
            "" if week is None else f" week {week}"
        )
    if task_path.endswith("run_backfill"):
        seasons = kwargs.get("seasons")
        text = (
            ", ".join(str(s) for s in seasons)
            if isinstance(seasons, list)
            else "seasons"
        )
        resources = kwargs.get("resources")
        if isinstance(resources, list) and resources:
            text += f" ({len(resources)} resources)"
        return text
    return f"run {kwargs.get('run_id')}"


def list_queued() -> list[QueuedJob]:
    """Return the sync jobs waiting for a worker, in the order they will start."""
    rows = DBTaskResult.objects.filter(
        status=TaskResultStatus.READY, task_path__in=SYNC_TASK_LABELS
    )
    jobs: list[QueuedJob] = []
    for position, row in enumerate(rows, start=1):
        raw = row.args_kwargs.get("kwargs", {}) if row.args_kwargs else {}
        kwargs = raw if isinstance(raw, dict) else {}
        jobs.append(
            QueuedJob(
                position=position,
                kind=SYNC_TASK_LABELS[row.task_path],
                scope=_scope(row.task_path, kwargs),
                enqueued_at=row.enqueued_at,
            )
        )
    return jobs
