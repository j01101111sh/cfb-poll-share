"""Task that grades games whose final score arrived or changed."""

import logging

from django.tasks import task

from predictions.services.grading_queue import grade_games as grade

logger = logging.getLogger(__name__)


@task(queue_name="default")
def grade_games(game_ids: list[int]) -> None:
    """Grade the given games (ids are JSON-serializable)."""
    count = grade(game_ids)
    logger.info("Graded %s of %s games", count, len(game_ids))
