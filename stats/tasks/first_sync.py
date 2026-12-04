"""Task that starts the first sync when a CFBD key first appears."""

import logging

from django.tasks import task

from stats.services import first_sync as first_sync_service

logger = logging.getLogger(__name__)


@task()
def first_sync() -> None:
    """Run the first sync if it is due; do nothing once any sync has run."""
    runs = first_sync_service.start_first_sync_if_due()
    for run in runs:
        logger.info("First sync run finished: %s", run)
