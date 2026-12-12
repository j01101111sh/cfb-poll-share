"""Task that builds the Group Poll for any poll week that has none yet."""

import logging

from django.tasks import task

from rankings.services.group_poll import publish_due_releases

logger = logging.getLogger(__name__)


@task(queue_name="default")
def publish_group_poll() -> None:
    """Build the newest poll week's Group Poll for every season with ballots."""
    created = publish_due_releases()
    logger.info("Group poll sweep built %d release(s)", len(created))
