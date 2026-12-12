"""Task that sends one queued webhook delivery."""

import logging

from django.tasks import task

from accounts.models import WebhookDelivery
from accounts.services.webhooks import attempt

logger = logging.getLogger(__name__)


@task()
def deliver_webhook(delivery_id: int) -> bool:
    """Send the delivery with this id; return whether it was sent."""
    delivery = (
        WebhookDelivery.objects.filter(pk=delivery_id)
        .select_related("endpoint")
        .first()
    )
    if delivery is None:
        logger.info("Webhook delivery %s no longer exists", delivery_id)
        return False
    return attempt(delivery)
