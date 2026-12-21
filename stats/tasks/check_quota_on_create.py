"""Task that checks the CFBD quota once when a key first appears."""

import logging

from django.tasks import task

from stats.services import quota_monitor
from stats.services.cfbd_errors import CfbdError

logger = logging.getLogger(__name__)


@task()
def check_quota_on_create() -> None:
    """Take one quota snapshot for a new key if ``QUOTA_CHECK_ON_CREATE`` is on.

    Runs even when ``SYNC_ENABLED`` is off. It costs nothing once any ``/info``
    call has been made, and a failed call is not retried.
    """
    if not quota_monitor.check_on_creation_is_due():
        return
    try:
        quota_monitor.check_quota_now()
    except CfbdError:
        logger.warning("The quota check on site creation failed", exc_info=True)
