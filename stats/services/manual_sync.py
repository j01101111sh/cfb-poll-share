"""Start, price and cancel syncs by hand from the operations pages.

Staff trigger an incremental sync or a one-week re-sync, or confirm a backfill
plan. Each is priced from the registry first (the same ``season_calls`` the
first sync and the backfill use), refused when it would eat the quota reserve,
and handed to the worker. Nothing here calls CFBD itself.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from stats.models import SyncRun
from stats.services import backfill
from stats.services.sync_orchestrator import CANCELLED_ERROR
from stats.services.sync_registry import SyncRegistry, registry
from stats.tasks.backfill import run_backfill as run_backfill_task
from stats.tasks.manual_sync import run_manual_sync as run_manual_sync_task

logger = logging.getLogger(__name__)

__all__ = [
    "CANCELLED_ERROR",
    "ManualSyncEstimate",
    "SyncBusyError",
    "estimate_manual_sync",
    "request_cancel",
    "running_runs",
    "start_backfill",
    "start_manual_sync",
]


class SyncBusyError(Exception):
    """A sync is already running, so another cannot start."""


@dataclass(frozen=True, slots=True)
class ManualSyncEstimate:
    """The calls a manual sync makes beside the quota it may spend."""

    season: int
    week: int | None
    # An upper bound: a single week usually makes fewer calls than a season.
    calls: int
    spendable: int
    used: int
    limit: int

    @property
    def fits(self) -> bool:
        """Whether the sync fits before the quota reserve."""
        return self.calls <= self.spendable


def estimate_manual_sync(
    season: int, week: int | None, sync_registry: SyncRegistry = registry
) -> ManualSyncEstimate:
    """Price a sync of ``season`` (one ``week``, or all) against this month's quota.

    Counts each resource's full-season calls (or its own estimate, for one that
    prices itself, like per-game efficiency) plus the quota snapshot after the
    run, since the registry does not know a per-week cost.
    """
    headroom = backfill.quota_headroom()
    return ManualSyncEstimate(
        season=season,
        week=week,
        calls=sum(
            sync_registry.calls_for(name, season, week)
            for name in sync_registry.names()
        )
        + backfill.SNAPSHOT_CALLS,
        spendable=headroom.spendable,
        used=headroom.used,
        limit=headroom.limit,
    )


def running_runs() -> list[SyncRun]:
    """Return the runs still going, newest first."""
    return list(SyncRun.objects.filter(status=SyncRun.Status.RUNNING))


def _ensure_idle() -> None:
    """Raise ``SyncBusyError`` if a run is in progress."""
    if SyncRun.objects.filter(status=SyncRun.Status.RUNNING).exists():
        raise SyncBusyError


def start_manual_sync(season: int, week: int | None) -> None:
    """Hand an incremental sync of ``season`` (and ``week``) to the worker.

    Raises:
        SyncBusyError: If a run is already in progress.
    """
    _ensure_idle()
    run_manual_sync_task.enqueue(season=season, week=week)
    logger.info("Manual sync enqueued for season %s week %s", season, week)


def start_backfill(seasons: Sequence[int], resources: Sequence[str] | None) -> None:
    """Hand a confirmed backfill to the worker.

    Raises:
        SyncBusyError: If a run is already in progress.
    """
    _ensure_idle()
    run_backfill_task.enqueue(
        seasons=list(seasons), resources=None if resources is None else list(resources)
    )
    logger.info("Backfill of %s enqueued from the ops page", list(seasons))


def request_cancel() -> int:
    """Ask every running sync to stop before its next resource; return how many.

    The run in flight finishes the resource it is on (its CFBD calls are
    already spent), then fails with ``CANCELLED_ERROR``. A cancelled backfill
    does not start its later seasons, and running it again resumes where it
    stopped.
    """
    count = SyncRun.objects.filter(status=SyncRun.Status.RUNNING).update(
        cancel_requested=True
    )
    logger.info("Cancel requested for %d running sync(s)", count)
    return count
