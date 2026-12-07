"""Receivers for stats signals that keep the backup lock tasks current."""

import logging

from django.dispatch import receiver

from predictions.services.lock_tasks import schedule_backup_lock, schedule_backup_locks
from stats.models import Game, SyncRun
from stats.signals import kickoff_changed, sync_completed

logger = logging.getLogger(__name__)


@receiver(sync_completed)
def queue_locks_after_sync(sender: object, **kwargs: object) -> None:
    """Queue backup lock tasks for the games a finished sync stored."""
    run = kwargs.get("run")
    if not isinstance(run, SyncRun) or run.kind == SyncRun.Kind.STATUS:
        return
    queued = schedule_backup_locks(run.season)
    logger.info("Queued %d backup lock tasks for season %s", queued, run.season)


@receiver(kickoff_changed)
def requeue_lock_for_moved_game(sender: object, **kwargs: object) -> None:
    """Queue a backup lock task for the game's new kickoff."""
    game = kwargs.get("game")
    if isinstance(game, Game):
        schedule_backup_lock(game)
