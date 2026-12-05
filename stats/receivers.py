"""Receivers for signals the stats app sends itself."""

import logging

from django.dispatch import receiver

from stats.models import SyncRun
from stats.services.leaderboard_cache import invalidate_season
from stats.signals import sync_completed

logger = logging.getLogger(__name__)


@receiver(sync_completed)
def drop_leaderboard_cache(sender: object, **kwargs: object) -> None:
    """Rebuild a season's cached leaderboards after a sync that changed its data."""
    run = kwargs.get("run")
    if not isinstance(run, SyncRun):
        logger.warning("sync_completed arrived without a run; cache left as it is")
        return
    if run.kind == SyncRun.Kind.STATUS:
        return
    invalidate_season(run.season)
