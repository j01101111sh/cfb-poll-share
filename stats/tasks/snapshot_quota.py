"""Task that records the CFBD quota once a day."""

import logging

from django.tasks import task

from core.services import runtime_settings
from stats.services import quota_monitor
from stats.services.cfbd_client import build_client

logger = logging.getLogger(__name__)


@task()
def snapshot_quota() -> None:
    """Take a quota snapshot unless syncs are off or one is under a day old."""
    if not runtime_settings.get_bool("SYNC_ENABLED"):
        logger.info("Skipping the quota snapshot: syncs are turned off")
        return
    with build_client() as client:
        quota_monitor.snapshot_daily(client)
