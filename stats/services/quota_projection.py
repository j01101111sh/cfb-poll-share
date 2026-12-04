"""Read-only view of the CFBD quota for the operations dashboard.

Combines the latest ``/info`` snapshot, the guard's usage figure and a burn-rate
projection to the end of the month. It never calls CFBD.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from stats.models import QuotaSnapshot
from stats.services import cfbd_quota
from stats.services.quota_monitor import BudgetLevel, budget_status
from stats.services.sync_projection import ScheduleProjection, project_schedule

# Early in the month a few calls would project to an absurd total, so the rate
# is measured over at least this long.
MIN_RATE_WINDOW = timedelta(days=1)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuotaPanel:
    """Everything the quota panel shows."""

    snapshot: QuotaSnapshot | None
    local_calls: int
    used: int
    limit: int
    percent: float
    level: BudgetLevel
    resets_at: datetime
    calls_per_day: float
    projected_total: int
    # When the budget runs out at the current rate, if that is before the reset.
    exhausted_on: datetime | None
    # What the active sync schedule costs in a peak in-season month.
    schedule: ScheduleProjection

    @property
    def projected_over_limit(self) -> bool:
        """Return whether the projection passes the monthly limit."""
        return self.projected_total > self.limit


def build_quota_panel(now: datetime) -> QuotaPanel:
    """Build the quota panel as of ``now``."""
    status = budget_status(now)
    snapshot = QuotaSnapshot.objects.first()
    start = cfbd_quota.month_start(now)
    # The reported reset time wins while it is still ahead; otherwise assume next month.
    default_reset = cfbd_quota.next_reset(now)
    resets_at = default_reset
    if (
        snapshot is not None
        and snapshot.resets_at is not None
        and snapshot.resets_at > now
    ):
        resets_at = snapshot.resets_at
    elapsed = max(now - start, MIN_RATE_WINDOW)
    per_day = status.used / (elapsed / timedelta(days=1))
    month_length = default_reset - start
    projected = round(per_day * (month_length / timedelta(days=1)))
    exhausted_on: datetime | None = None
    if per_day > 0 and status.used < status.limit:
        candidate = now + timedelta(days=(status.limit - status.used) / per_day)
        if candidate < resets_at:
            exhausted_on = candidate
    return QuotaPanel(
        snapshot=snapshot,
        local_calls=cfbd_quota.calls_this_month(now),
        used=status.used,
        limit=status.limit,
        percent=status.percent,
        level=status.level,
        resets_at=resets_at,
        calls_per_day=per_day,
        projected_total=projected,
        exhausted_on=exhausted_on,
        schedule=project_schedule(status.limit),
    )
