"""Watch the CFBD quota with ``/info`` and guard the monthly budget.

``/info`` is treated as a billable call: it goes through the CFBD client, so the
ledger counts it, and snapshots are rate limited. The ledger alone cannot see
anything else that uses the same key, so each snapshot is reconciled against it
and the larger figure wins when the guard decides.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from django.urls import reverse
from django.utils import timezone

from accounts.models import NotificationKind
from accounts.services.notifications import notify_staff
from core.services import runtime_settings
from stats.models import ApiCallLog, QuotaSnapshot, SyncRun
from stats.services import cfbd_quota
from stats.services.cfbd_client import JSONValue, ResponseSource, build_client
from stats.services.cfbd_errors import CfbdBudgetPausedError

logger = logging.getLogger(__name__)

INFO_ENDPOINT = "/info"

# The /info field names are not confirmed against a live response (E5-11 records
# one), so each value is looked up under every plausible name.
_LIMIT_KEYS = ("monthlyLimit", "limit", "monthlyCallLimit", "callLimit")
_USED_KEYS = ("usedCalls", "used", "callsUsed", "monthlyUsed")
_REMAINING_KEYS = ("remainingCalls", "remaining", "callsRemaining")
_RESET_KEYS = ("resetsAt", "resetAt", "resetDate", "resetsOn", "nextReset")


class BudgetLevel(StrEnum):
    """How much of the monthly budget is spent."""

    OK = "ok"
    WARNING = "warning"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    """The guard's view of the month: usage, limit and what it allows."""

    used: int
    limit: int
    level: BudgetLevel

    @property
    def percent(self) -> float:
        """Percent of the limit used."""
        return self.used / self.limit * 100


def _first_int(body: dict[str, JSONValue], keys: tuple[str, ...]) -> int | None:
    """Return the first non-negative integer found under ``keys``, else ``None``."""
    for key in keys:
        value = body.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def _first_datetime(
    body: dict[str, JSONValue], keys: tuple[str, ...]
) -> datetime | None:
    """Return the first ISO 8601 timestamp found under ``keys`` as aware UTC."""
    for key in keys:
        value = body.get(key)
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def parse_info(
    body: JSONValue,
) -> tuple[int | None, int | None, int | None, datetime | None]:
    """Read ``(limit, used, remaining, resets_at)`` from an ``/info`` body.

    Any figure may be ``None``. A missing ``used`` or ``remaining`` is derived
    from the other one when the limit is known.
    """
    if not isinstance(body, dict):
        return None, None, None, None
    limit = _first_int(body, _LIMIT_KEYS)
    used = _first_int(body, _USED_KEYS)
    remaining = _first_int(body, _REMAINING_KEYS)
    if limit is not None:
        if used is None and remaining is not None:
            used = max(limit - remaining, 0)
        elif remaining is None and used is not None:
            remaining = max(limit - used, 0)
    return limit, used, remaining, _first_datetime(body, _RESET_KEYS)


def take_snapshot(
    client: ResponseSource,
    source: QuotaSnapshot.Source,
    *,
    sync_run: SyncRun | None = None,
) -> QuotaSnapshot:
    """Call ``/info`` once and store what it reports.

    Raises:
        CfbdError: If the call fails; nothing is stored.
    """
    body = client.get(INFO_ENDPOINT)
    now = timezone.now()
    limit, used, remaining, resets_at = parse_info(body)
    snapshot = QuotaSnapshot.objects.create(
        taken_at=now,
        source=source,
        limit=limit,
        used=used,
        remaining=remaining,
        resets_at=resets_at,
        local_calls=cfbd_quota.calls_this_month(now),
        sync_run=sync_run,
    )
    _reconcile(snapshot)
    status = budget_status(now)
    if status.level is not BudgetLevel.OK:
        logger.warning(
            "CFBD quota %.0f%% used (%d of %d calls): %s",
            status.percent,
            status.used,
            status.limit,
            status.level.value,
        )
        # One alert per level per month, however many snapshots follow.
        notify_staff(
            NotificationKind.QUOTA_WARNING,
            title=f"CFBD quota {status.percent:.0f}% used",
            body=f"{status.used} of {status.limit} calls this month "
            f"({status.level.value}).",
            link=reverse("core:ops-dashboard"),
            dedupe_key=f"quota:{status.level.value}:{now:%Y-%m}",
        )
    return snapshot


def _reconcile(snapshot: QuotaSnapshot) -> None:
    """Log when CFBD counts more calls than our ledger, which means the key is shared."""
    if snapshot.used is not None and snapshot.used > snapshot.local_calls:
        logger.warning(
            "CFBD reports %d calls used this month but the ledger counted %d; "
            "something else is using this key",
            snapshot.used,
            snapshot.local_calls,
        )


def snapshot_is_due(now: datetime, *, min_interval: timedelta) -> bool:
    """Return whether no snapshot was taken within ``min_interval`` of ``now``."""
    latest = QuotaSnapshot.objects.first()
    return latest is None or now - latest.taken_at >= min_interval


def snapshot_after_sync(client: ResponseSource, run: SyncRun) -> QuotaSnapshot | None:
    """Take a snapshot after ``run`` unless one was taken recently.

    The gap is ``QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES``, so frequent game-day
    syncs do not spend the quota on checking it. Returns ``None`` when skipped.
    """
    gap = timedelta(
        minutes=runtime_settings.get_int("QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES")
    )
    if not snapshot_is_due(timezone.now(), min_interval=gap):
        return None
    return take_snapshot(client, QuotaSnapshot.Source.SYNC, sync_run=run)


def refresh_interval() -> timedelta:
    """Return how old the latest snapshot may get, from ``QUOTA_REFRESH_INTERVAL_DAYS``."""
    return timedelta(days=runtime_settings.get_int("QUOTA_REFRESH_INTERVAL_DAYS"))


def snapshot_scheduled(client: ResponseSource) -> QuotaSnapshot | None:
    """Take a snapshot unless one is newer than the refresh interval.

    Returns ``None`` when skipped.
    """
    if not snapshot_is_due(timezone.now(), min_interval=refresh_interval()):
        return None
    return take_snapshot(client, QuotaSnapshot.Source.DAILY)


def snapshot_now(client: ResponseSource) -> QuotaSnapshot:
    """Take a snapshot right away, whatever the interval and ``SYNC_ENABLED``.

    Raises:
        CfbdError: If the call fails; nothing is stored.
    """
    return take_snapshot(client, QuotaSnapshot.Source.MANUAL)


def check_quota_now() -> QuotaSnapshot:
    """Take a manual snapshot with a fresh client, for the operations page.

    Costs one call and is never retried.

    Raises:
        CfbdError: If no key is set, or the call fails; nothing is stored.
    """
    with build_client(max_retries=0) as client:
        return snapshot_now(client)


def check_on_creation_is_due() -> bool:
    """Return whether the one-time check on key creation should run now.

    It needs the setting on, a key, and no ``/info`` call ever made, so a key
    that fails is tried once and never retried by the 5 minute poll.
    """
    if not runtime_settings.get_bool("QUOTA_CHECK_ON_CREATE"):
        return False
    if not runtime_settings.get_str("CFBD_API_KEY"):
        return False
    return not ApiCallLog.objects.filter(endpoint=INFO_ENDPOINT).exists()


def budget_status(now: datetime) -> BudgetStatus:
    """Work out this month's usage and the guard level.

    The limit comes from the month's latest snapshot, else ``CFBD_MONTHLY_LIMIT``.
    Usage is the larger of our ledger's month count and the snapshot's reported
    use plus the calls logged since, so calls made by anything else on the key
    still count.
    """
    start = cfbd_quota.month_start(now)
    local = cfbd_quota.calls_this_month(now)
    snapshot = QuotaSnapshot.objects.filter(taken_at__gte=start).first()
    limit = runtime_settings.get_int("CFBD_MONTHLY_LIMIT")
    used = local
    if snapshot is not None:
        if snapshot.limit is not None and snapshot.limit > 0:
            limit = snapshot.limit
        if snapshot.used is not None:
            since = ApiCallLog.objects.filter(
                requested_at__gt=snapshot.taken_at
            ).count()
            used = max(local, snapshot.used + since)
    pause = runtime_settings.get_int("QUOTA_PAUSE_PERCENT")
    # A warn threshold above the pause one would never be seen.
    warn = min(runtime_settings.get_int("QUOTA_WARN_PERCENT"), pause)
    percent = used / limit * 100
    if percent >= pause:
        level = BudgetLevel.PAUSED
    elif percent >= warn:
        level = BudgetLevel.WARNING
    else:
        level = BudgetLevel.OK
    return BudgetStatus(used=used, limit=limit, level=level)


def ensure_budget(*, essential: bool, now: datetime | None = None) -> BudgetStatus:
    """Return the budget status, or raise if work that is not essential must pause.

    Raises:
        CfbdBudgetPausedError: If the pause threshold is reached and ``essential``
            is false.
    """
    status = budget_status(now or timezone.now())
    if status.level is BudgetLevel.PAUSED and not essential:
        raise CfbdBudgetPausedError(status.used, status.limit)
    return status
