"""Backup task that runs the lock sweep when one game's lock window opens."""

import logging

from django.tasks import task

from predictions.services.lock_sweep import run_lock_sweep

logger = logging.getLogger(__name__)


@task(queue_name="locks")
def lock_game(game_id: int) -> None:
    """Lock picks now, in case the scheduled sweep has not reached ``game_id``.

    The task is deferred to the game's lock window. It does not trust its own
    timing: the sweep rereads every game and only acts on windows that are open
    at this moment, so a task left over from a kickoff that has since moved is
    harmless, and running it twice does nothing the second time.
    """
    logger.info("Backup lock task for game %s", game_id)
    summary = run_lock_sweep()
    logger.info("Backup lock for game %s finished: %s", game_id, summary)
