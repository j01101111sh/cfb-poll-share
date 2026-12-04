"""Task that runs a sync started by staff from the operations page."""

import logging

from django.tasks import task

from stats.models import SyncRun
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_orchestrator import run_sync

logger = logging.getLogger(__name__)


@task()
def run_manual_sync(season: int, week: int | None = None) -> None:
    """Run an incremental sync of ``season`` (and ``week``); progress is on its run."""
    try:
        run_sync(SyncRun.Kind.INCREMENTAL, season, week)
    except SyncAlreadyRunningError:
        logger.warning(
            "Manual sync of %s week %s skipped: another sync runs", season, week
        )
