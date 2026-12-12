"""Task that deletes old read notifications."""

import logging

from django.tasks import task

from accounts.services.notifications import prune_old
from accounts.services.webhooks import prune_deliveries
from core.services import runtime_settings

logger = logging.getLogger(__name__)


@task()
def prune_notifications() -> int:
    """Delete read notifications and finished webhook deliveries past retention."""
    days = runtime_settings.get_int("NOTIFICATION_RETENTION_DAYS")
    deleted = prune_old(days)
    deliveries = prune_deliveries(days)
    logger.info(
        "Pruned %s old notifications, %s webhook deliveries", deleted, deliveries
    )
    return deleted
