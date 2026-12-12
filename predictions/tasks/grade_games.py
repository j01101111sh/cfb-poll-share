"""Task that grades games whose final score arrived or changed."""

import logging

from django.tasks import task

from predictions.services.grading_notices import notify_graded
from predictions.services.grading_queue import grade_game_ids

logger = logging.getLogger(__name__)


@task(queue_name="default")
def grade_games(game_ids: list[int]) -> None:
    """Grade the given games (ids are JSON-serializable)."""
    graded = grade_game_ids(game_ids)
    logger.info("Graded %s of %s games", len(graded), len(game_ids))
    notify_graded(graded)
