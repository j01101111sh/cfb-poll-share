"""Task that runs the light game-day status sync when games are being played."""

import logging

from django.tasks import task
from django.utils import timezone

from stats.services import sync_schedule

logger = logging.getLogger(__name__)


@task(queue_name="sync")
def status_sync() -> None:
    """Sync scores and kickoff changes if games are on and the interval is up."""
    for run in sync_schedule.run_status_sync(timezone.now()):
        logger.info("Status sync run finished: %s", run)
