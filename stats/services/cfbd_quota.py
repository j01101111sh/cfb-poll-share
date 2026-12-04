"""Track whether the CFBD monthly quota is spent, and how much is used."""

import logging
from datetime import UTC, datetime

from stats.models import ApiCallLog, CfbdQuotaState

logger = logging.getLogger(__name__)


def month_start(now: datetime) -> datetime:
    """Return the first instant of ``now``'s calendar month, in UTC."""
    utc = now.astimezone(UTC)
    return utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_reset(now: datetime) -> datetime:
    """Return the start of next month in UTC, when the monthly quota is assumed to reset.

    CFBD's reset moment is not documented precisely, so this is the safe
    assumption used when the 429 carries no ``Retry-After`` header.
    """
    start = month_start(now)
    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


def exhausted_until(now: datetime) -> datetime | None:
    """Return when the quota resets if it is spent at ``now``, else ``None``."""
    until = CfbdQuotaState.load().exhausted_until
    if until is not None and until > now:
        return until
    return None


def mark_exhausted(until: datetime, now: datetime) -> None:
    """Record that CFBD answered 429, so nothing is sent before ``until``."""
    state = CfbdQuotaState.load()
    state.exhausted_until = until
    state.marked_at = now
    state.save(update_fields=["exhausted_until", "marked_at"])
    logger.warning("CFBD quota exhausted; no calls until %s", until.isoformat())


def clear_exhausted() -> None:
    """Forget a recorded 429, for example after the host raised the quota."""
    CfbdQuotaState.load()
    CfbdQuotaState.objects.filter(pk=CfbdQuotaState.SINGLETON_ID).update(
        exhausted_until=None, marked_at=None
    )


def calls_this_month(now: datetime) -> int:
    """Count the requests logged since the start of ``now``'s month."""
    return ApiCallLog.objects.filter(requested_at__gte=month_start(now)).count()
