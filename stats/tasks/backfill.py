"""Task that runs a confirmed historical backfill in the background."""

import logging

from django.tasks import task

from stats.services import backfill

logger = logging.getLogger(__name__)


@task()
def run_backfill(seasons: list[int], resources: list[str] | None = None) -> None:
    """Backfill ``seasons``; progress is on each season's ``SyncRun``."""
    result = backfill.run_backfill(seasons, resources)
    logger.info(
        "Backfill finished: %d runs, %s",
        len(result.ran),
        result.stopped or "all seasons done",
    )
