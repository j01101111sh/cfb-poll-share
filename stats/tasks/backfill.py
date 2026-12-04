"""Task that runs a confirmed historical backfill in the background."""

import logging

from django.tasks import task

from stats.services import backfill

logger = logging.getLogger(__name__)


@task()
def run_backfill(seasons: list[int]) -> None:
    """Backfill ``seasons``; progress is on each season's ``SyncRun``."""
    result = backfill.run_backfill(seasons)
    logger.info(
        "Backfill finished: %d runs, %s",
        len(result.ran),
        result.stopped or "all seasons done",
    )
