"""Access rule and panel data for the staff-only operations dashboard.

The dashboard reads what other services already record: the quota snapshots, the
sync ledger, the scheduler's state and worker heartbeats. It never calls CFBD.
"""

from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from core.models import ScheduleState
from core.services.heartbeat import last_heartbeat_at
from core.services.tables import Column, Table, build_table
from predictions.services.lock_panel import LockPanel, build_lock_panel
from stats.services.quality_panel import QualityPanel, build_quality_panel
from stats.services.quota_projection import QuotaPanel, build_quota_panel
from stats.services.recent_sync_runs import (
    describe_run_scope,
    format_duration,
    recent_runs,
)

# Panel slugs, in page order. Each has a ``<slug>_panel`` partial in the template.
PANELS: tuple[str, ...] = ("quota", "runs", "quality", "worker", "locks")
UPCOMING_JOB_LIMIT = 8


def can_view_ops_dashboard(user: AbstractBaseUser | AnonymousUser) -> bool:
    """Return whether ``user`` may open the dashboard: active staff only."""
    # is_staff lives on AbstractUser, not AbstractBaseUser, so read it safely.
    return bool(
        user.is_authenticated and user.is_active and getattr(user, "is_staff", False)
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkerPanel:
    """The worker heartbeat and what the scheduler plans next."""

    last_heartbeat_at: datetime | None
    age_seconds: int | None
    max_age_seconds: int
    jobs: Table

    @property
    def alive(self) -> bool:
        """Return whether a heartbeat is recent enough to call the worker up."""
        return self.age_seconds is not None and self.age_seconds <= self.max_age_seconds


def build_runs_table() -> Table:
    """Build the recent sync runs table."""
    rows = [
        (
            timezone.localtime(row.run.started_at).strftime("%b %d %H:%M %Z"),
            format_html(
                '<a href="{}" class="underline">{}</a>',
                reverse("core:ops-sync-run", args=[row.run.pk]),
                describe_run_scope(row.run),
            ),
            row.run.get_status_display(),
            row.run.calls_used,
            row.run.rows_upserted,
            format_duration(row.duration),
        )
        for row in recent_runs()
    ]
    return build_table(
        caption="Recent sync runs (times in UTC)",
        columns=(
            Column(label="Started"),
            Column(label="Run"),
            Column(label="Status"),
            Column(label="Calls", numeric=True),
            Column(label="Rows", numeric=True),
            Column(label="Took", numeric=True),
        ),
        rows=rows,
        empty_title="No sync runs yet",
        empty_message="Runs appear here after the first sync.",
        table_id="ops-runs",
    )


def build_jobs_table() -> Table:
    """Build the table of the next scheduled jobs, soonest first."""
    rows = [
        (
            state.name,
            state.spec,
            timezone.localtime(state.next_run_at).strftime("%b %d %H:%M %Z"),
            "never"
            if state.last_enqueued_at is None
            else timezone.localtime(state.last_enqueued_at).strftime("%b %d %H:%M %Z"),
        )
        for state in ScheduleState.objects.order_by("next_run_at")[:UPCOMING_JOB_LIMIT]
    ]
    return build_table(
        caption="Next scheduled jobs (times in UTC)",
        columns=(
            Column(label="Job"),
            Column(label="Schedule"),
            Column(label="Next run", numeric=True),
            Column(label="Last run", numeric=True),
        ),
        rows=rows,
        empty_title="No jobs scheduled",
        empty_message="The scheduler has not started yet.",
        table_id="ops-jobs",
    )


def build_worker_panel(now: datetime) -> WorkerPanel:
    """Build the worker panel as of ``now``."""
    last = last_heartbeat_at()
    return WorkerPanel(
        last_heartbeat_at=last,
        age_seconds=None if last is None else max(int((now - last).total_seconds()), 0),
        max_age_seconds=settings.WORKER_HEARTBEAT_MAX_AGE_SECONDS,
        jobs=build_jobs_table(),
    )


def build_panel_context(panel: str, now: datetime) -> dict[str, object]:
    """Return the template context for one panel.

    Raises:
        KeyError: If ``panel`` is not one of ``PANELS``.
    """
    if panel == "quota":
        quota: QuotaPanel = build_quota_panel(now)
        return {"quota": quota}
    if panel == "runs":
        return {"runs_table": build_runs_table()}
    if panel == "quality":
        quality: QualityPanel = build_quality_panel()
        return {"quality": quality}
    if panel == "worker":
        return {"worker": build_worker_panel(now)}
    if panel == "locks":
        locks: LockPanel = build_lock_panel(now)
        return {"locks": locks}
    raise KeyError(panel)
