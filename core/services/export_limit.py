"""Rate limit on exports, per signed-in member (E11-05).

Exports are the heaviest reads the app serves, and the data is licensed for
private use, so a member may start only so many in a window. Every request
counts, including one that is later cut short.
"""

import logging

from accounts.services.rate_limit import FailureLimit
from core.services import runtime_settings

logger = logging.getLogger(__name__)

MAX_SETTING = "EXPORT_MAX_PER_USER"
WINDOW_SETTING = "EXPORT_WINDOW_MINUTES"

TOO_MANY_EXPORTS = "You have started too many exports recently. Try again in a while."


class ExportRateLimitedError(Exception):
    """Raised when a member has used up their exports for the window."""

    def __init__(self, retry_after: int) -> None:
        """Remember how many seconds the window lasts, for ``Retry-After``."""
        super().__init__(TOO_MANY_EXPORTS)
        self.retry_after = retry_after


def _limit() -> FailureLimit:
    """Return the limit from the runtime settings, read on every call."""
    return FailureLimit(
        scope="export-user",
        max_failures=runtime_settings.get_int(MAX_SETTING),
        window_seconds=runtime_settings.get_int(WINDOW_SETTING) * 60,
    )


def count_export(user_id: int) -> None:
    """Count one export for ``user_id``, or raise if the window is used up.

    Raises ``ExportRateLimitedError`` when the member already has the maximum
    exports in the window; the refused request is not counted again.
    """
    limit = _limit()
    subject = str(user_id)
    if limit.is_blocked(subject):
        logger.warning("Export refused, rate limit reached: user=%d", user_id)
        raise ExportRateLimitedError(limit.window_seconds)
    limit.record(subject)
