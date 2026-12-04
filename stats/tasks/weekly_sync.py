"""Task that runs the weekly in-season sync when it is due."""

import logging

from django.tasks import task
from django.utils import timezone

from stats.services import sync_schedule

logger = logging.getLogger(__name__)


@task(queue_name="sync")
def weekly_sync() -> None:
    """Run the weekly sync if this week's slot has come and steps remain."""
    for run in sync_schedule.run_weekly_sync(timezone.now()):
        logger.info("Weekly sync run finished: %s", run)
