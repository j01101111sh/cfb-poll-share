"""Receivers for signals the stats app sends."""

import logging

from django.dispatch import receiver

from predictions.services.grading_queue import games_needing_grading
from predictions.tasks.grade_games import grade_games
from stats.models import SyncRun
from stats.signals import sync_completed

logger = logging.getLogger(__name__)


@receiver(sync_completed)
def enqueue_grading(sender: object, **kwargs: object) -> None:
    """Enqueue grading for games that became final or changed score in a sync."""
    run = kwargs.get("run")
    if not isinstance(run, SyncRun):
        logger.warning("sync_completed arrived without a run; nothing graded")
        return
    # Only a fully successful run is trusted; a failed or partial one enqueues nothing.
    if run.status != SyncRun.Status.SUCCEEDED:
        return
    game_ids = games_needing_grading(run.season, run.weeks_touched)
    if not game_ids:
        return
    grade_games.enqueue(game_ids=game_ids)
    logger.info("Enqueued grading of %s games after sync run %s", len(game_ids), run.pk)
