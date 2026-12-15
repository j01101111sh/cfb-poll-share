"""Data for the manual sync and backfill wizard pages.

Turns the priced plans from the stats services into what the confirmation
page shows: a few labelled rows, the total, the quota and whether it fits.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from django.conf import settings
from django.utils import timezone

from core.services import runtime_settings
from core.services.heartbeat import last_heartbeat_at
from stats.models import SyncRun
from stats.services import backfill, manual_sync, queued_jobs
from stats.services.sync_registry import registry

logger = logging.getLogger(__name__)

NOTICES = {
    "manual": "Sync started. Progress shows below.",
    "backfill": "Backfill started. Progress shows below.",
    "cancelled": "Cancel requested. The run stops before its next resource.",
    "idle": "Nothing is running.",
    "busy": "A sync is already running. Wait for it or cancel it first.",
    "restart": "Restart started. Progress shows below.",
}


@dataclass(frozen=True, slots=True)
class ConfirmRow:
    """One line of a confirmation: a label and the calls it costs."""

    label: str
    calls: int
    note: str = ""


@dataclass(frozen=True, slots=True)
class Confirmation:
    """What staff must see before a sync starts."""

    heading: str
    rows: tuple[ConfirmRow, ...]
    total: int
    used: int
    limit: int
    spendable: int
    fits: bool
    # False when the plan has nothing to do or does not fit.
    can_confirm: bool
    message: str = ""
    hidden: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    # Sync jobs already enqueued and not yet started, shown as a duplicate warning.
    queued: int = field(default_factory=lambda: len(queued_jobs.list_queued()))


def manual_confirmation(season: int, week: int | None) -> Confirmation:
    """Price an incremental sync (or a one-week re-sync) for the confirm page."""
    estimate = manual_sync.estimate_manual_sync(season, week)
    scope = f"season {season}" + (f" week {week}" if week is not None else "")
    rows = (
        *(
            ConfirmRow(name, registry.calls_for(name, season, week))
            for name in registry.names()
        ),
        ConfirmRow("quota snapshot", backfill.SNAPSHOT_CALLS),
    )
    return Confirmation(
        heading=f"Sync {scope}",
        rows=rows,
        total=estimate.calls,
        used=estimate.used,
        limit=estimate.limit,
        spendable=estimate.spendable,
        fits=estimate.fits,
        can_confirm=estimate.fits,
        message=(
            "A single week usually costs less than this upper bound."
            if week is not None
            else ""
        ),
        hidden=(("season", str(season)), ("week", "" if week is None else str(week))),
    )


def restart_confirmation(run: SyncRun) -> Confirmation:
    """Price restarting a failed ``run`` (only what it did not finish)."""
    estimate = manual_sync.estimate_restart(run)
    rows = (
        *(
            ConfirmRow(name, registry.calls_for(name, run.season, run.week))
            for name in manual_sync.remaining_resources(run)
        ),
        ConfirmRow("quota snapshot", backfill.SNAPSHOT_CALLS),
    )
    return Confirmation(
        heading=f"Restart {run}",
        rows=rows,
        total=estimate.calls,
        used=estimate.used,
        limit=estimate.limit,
        spendable=estimate.spendable,
        fits=estimate.fits,
        can_confirm=estimate.fits,
        message=(
            "Finished resources and finished weeks or games are skipped, so "
            "this is an upper bound."
        ),
    )


def backfill_confirmation(spec: str, resources: Sequence[str]) -> Confirmation:
    """Price a backfill of ``spec`` for the confirm page."""
    seasons = backfill.parse_seasons(spec)
    plan = backfill.build_plan(seasons, resources=resources)
    rows = tuple(
        ConfirmRow(
            str(season.season),
            season.calls,
            "already loaded, skipped" if season.loaded else "",
        )
        for season in plan.seasons
    )
    if plan.total_calls == 0:
        message = "Nothing to do: every season is already loaded."
    elif not plan.fits:
        message = (
            f"This needs {plan.total_calls} calls but only {plan.spendable} fit "
            f"before the {plan.reserve}-call reserve. Pick fewer seasons."
        )
    else:
        message = (
            f"The {plan.reserve}-call reserve for locking and grading stays untouched."
        )
    return Confirmation(
        heading="Backfill " + ", ".join(str(s.season) for s in plan.seasons),
        rows=rows,
        total=plan.total_calls,
        used=plan.used,
        limit=plan.limit,
        spendable=plan.spendable,
        fits=plan.fits,
        can_confirm=plan.fits and plan.total_calls > 0,
        message=message,
        hidden=(("seasons", spec), *(("resources", name) for name in resources)),
    )


def worker_is_stale(now: datetime | None = None) -> bool:
    """Return whether no worker has reported in recently enough to start jobs."""
    now = now or timezone.now()
    last = last_heartbeat_at()
    return (
        last is None
        or (now - last).total_seconds() > settings.WORKER_HEARTBEAT_MAX_AGE_SECONDS
    )


def start_blockers(now: datetime | None = None) -> tuple[str, ...]:
    """Return why a started sync or backfill would silently do nothing.

    A confirmed sync is only queued; a worker has to pick it up, and it needs a
    CFBD key to make any call. Without them the page used to say "started" while
    nothing ran, so starting is refused until both are in place. An empty tuple
    means it is safe to start.
    """
    problems: list[str] = []
    if not runtime_settings.get_str("CFBD_API_KEY"):
        problems.append(
            "No CFBD API key is set. Add one in the admin under Core > Site "
            "settings (or set CFBD_API_KEY) before syncing."
        )
    now = now or timezone.now()
    last = last_heartbeat_at()
    limit = settings.WORKER_HEARTBEAT_MAX_AGE_SECONDS
    if last is None:
        problems.append(
            "No task worker has reported in yet, so nothing would pick the sync "
            "up. Start the worker and scheduler services (the scheduler "
            "triggers the heartbeat), then wait a minute and reload."
        )
    elif (now - last).total_seconds() > limit:
        problems.append(
            f"The task worker last reported {int((now - last).total_seconds())} "
            f"seconds ago (limit {limit}). It looks stopped, so a sync would "
            "wait in the queue. Check the worker and scheduler services."
        )
    if problems:
        logger.warning("Sync start refused: %s", "; ".join(problems))
    return tuple(problems)
