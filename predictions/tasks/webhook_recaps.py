"""Tasks that send the weekend webhook recaps."""

import logging

from django.tasks import task

from predictions.services.webhook_recaps import grading_recap, lock_recap

logger = logging.getLogger(__name__)


@task()
def send_lock_recap() -> int:
    """Send the Saturday lock recap; return how many endpoints got it."""
    sent = lock_recap()
    logger.info("Lock recap queued for %s endpoints", sent)
    return sent


@task()
def send_grading_recap() -> int:
    """Send the Sunday grading recap; return how many endpoints got it."""
    sent = grading_recap()
    logger.info("Grading recap queued for %s endpoints", sent)
    return sent
