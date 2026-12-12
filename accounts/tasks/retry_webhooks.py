"""Task that retries webhook deliveries that failed or never started."""

import logging

from django.tasks import task

from accounts.services.webhooks import retry_due

logger = logging.getLogger(__name__)


@task()
def retry_webhooks() -> int:
    """Attempt every delivery that is due; return how many were attempted."""
    count = retry_due()
    if count:
        logger.info("Retried %s webhook deliveries", count)
    return count
