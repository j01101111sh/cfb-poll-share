"""Task that restarts a failed sync from the operations page."""

import logging

from django.tasks import task

from stats.models import SyncRun
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_orchestrator import run_sync

logger = logging.getLogger(__name__)


@task()
def restart_sync(run_id: int) -> None:
    """Resume the failed run ``run_id``: redo only what did not finish.

    Calls ``run_sync`` for the run's own scope and resources, which skips the
    finished resources and units and retries the rest.
    """
    run = SyncRun.objects.filter(pk=run_id).first()
    if run is None:
        logger.warning("Restart skipped: sync run %s no longer exists", run_id)
        return
    try:
        run_sync(
            SyncRun.Kind(run.kind),
            run.season,
            run.week,
            resources=run.requested_resources,
        )
    except SyncAlreadyRunningError:
        logger.warning("Restart of sync run %s skipped: another sync runs", run_id)
