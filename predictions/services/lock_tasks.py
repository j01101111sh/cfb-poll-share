"""Backup per-game lock tasks, deferred to when each game's lock window opens.

The scheduled sweep is the main lock path. These tasks back it up where the
task backend can defer work (``run_after``): if the scheduler is down but a
worker is up, the deferred task still fires at the right moment. They are
queued after a sync stores games or moves a kickoff. A task that is queued
twice, or for a kickoff that later moved, does no harm (see ``lock_game``).
"""

import logging
from datetime import datetime, timedelta

from django.tasks.exceptions import InvalidTask
from django.utils import timezone

from predictions.services.lock_window import lock_opens_at
from predictions.tasks.lock_game import lock_game
from stats.models import Game

logger = logging.getLogger(__name__)

# How far ahead a sync queues backup tasks; the weekly sync runs well inside it.
BACKUP_HORIZON = timedelta(days=8)


def schedule_backup_lock(game: Game, now: datetime | None = None) -> bool:
    """Queue a deferred lock task for ``game`` if its window has not opened yet.

    Returns whether a task was queued. Nothing is queued when the backend
    cannot defer tasks, the game has no date, is finished or cancelled, or its
    window is already open (the sweep handles that).
    """
    moment = now if now is not None else timezone.now()
    if game.completed or game.cancelled:
        return False
    opens_at = lock_opens_at(game)
    if opens_at is None or opens_at <= moment:
        return False
    if not lock_game.get_backend().supports_defer:
        logger.debug("Task backend cannot defer; relying on the lock sweep")
        return False
    try:
        lock_game.using(run_after=opens_at).enqueue(game_id=game.pk)
    except InvalidTask:
        logger.warning("Could not defer a lock task for game %s", game.pk)
        return False
    return True


def schedule_backup_locks(season: int, now: datetime | None = None) -> int:
    """Queue backup lock tasks for a season's games inside the horizon; return how many."""
    moment = now if now is not None else timezone.now()
    games = Game.objects.filter(
        season_id=season,
        start_date__gt=moment,
        start_date__lte=moment + BACKUP_HORIZON,
        completed=False,
        cancelled=False,
    )
    return sum(schedule_backup_lock(game, moment) for game in games)
