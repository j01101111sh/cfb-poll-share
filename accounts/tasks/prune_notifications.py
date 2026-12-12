"""Task that deletes old read notifications."""

import logging

from django.tasks import task

from accounts.services.notifications import prune_old
from core.services import runtime_settings

logger = logging.getLogger(__name__)


@task()
def prune_notifications() -> int:
    """Delete read notifications older than the retention setting."""
    deleted = prune_old(runtime_settings.get_int("NOTIFICATION_RETENTION_DAYS"))
    logger.info("Pruned %s old notifications", deleted)
    return deleted
