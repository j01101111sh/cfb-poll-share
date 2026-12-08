"""Receivers for stats signals: backup lock tasks and grading."""

import logging

from django.dispatch import receiver

from predictions.services.grading_queue import games_needing_grading
from predictions.services.lock_tasks import schedule_backup_lock, schedule_backup_locks
from predictions.services.schedule_changes import void_stale_picks
from predictions.tasks.grade_games import grade_games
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
        # A postponed game's pick is voided now, so the model can lock it again.
        void_stale_picks(game_ids=[game.pk])
        schedule_backup_lock(game)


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
    # Void picks a schedule change invalidated before anything is graded.
    void_stale_picks()
    game_ids = games_needing_grading(run.season, run.weeks_touched)
    if not game_ids:
        return
    grade_games.enqueue(game_ids=game_ids)
    logger.info("Enqueued grading of %s games after sync run %s", len(game_ids), run.pk)
