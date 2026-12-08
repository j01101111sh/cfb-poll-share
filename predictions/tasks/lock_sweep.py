"""Task that locks picks for games whose lock window is open."""

import logging

from django.tasks import task

from predictions.services.lock_sweep import run_lock_sweep

logger = logging.getLogger(__name__)


@task(queue_name="locks")
def lock_sweep() -> None:
    """Lock picks for every active model and record the locks that were missed."""
    summary = run_lock_sweep()
    logger.info("Lock sweep finished: %s", summary)
