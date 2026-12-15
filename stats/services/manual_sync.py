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
from stats.tasks.restart_sync import restart_sync as restart_sync_task

logger = logging.getLogger(__name__)

__all__ = [
    "CANCELLED_ERROR",
    "ManualSyncEstimate",
    "SyncBusyError",
    "estimate_manual_sync",
    "estimate_restart",
    "is_restartable",
    "remaining_resources",
    "request_cancel",
    "running_runs",
    "start_backfill",
    "start_manual_sync",
    "start_restart",
]

# Kinds a person can restart; status checks repeat on their own schedule and a
# re-derive reads the archive, so neither needs a button.
RESTARTABLE_KINDS = frozenset(
    {SyncRun.Kind.FULL, SyncRun.Kind.INCREMENTAL, SyncRun.Kind.BACKFILL}
)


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


def is_restartable(run: SyncRun) -> bool:
    """Return whether restarting ``run`` would resume it.

    The orchestrator resumes only the latest run of a scope, so an older failed
    run, or one a later run already resumed, cannot be restarted.
    """
    if run.status != SyncRun.Status.FAILED or run.kind not in RESTARTABLE_KINDS:
        return False
    latest = SyncRun.objects.filter(
        kind=run.kind, season=run.season, week=run.week
    ).first()
    return latest is not None and latest.pk == run.pk


def remaining_resources(
    run: SyncRun, sync_registry: SyncRegistry = registry
) -> list[str]:
    """Return the resources a restart of ``run`` would still run, in order."""
    names = sync_registry.ordered(run.requested_resources)
    return [name for name in names if name not in run.completed_resources]


def estimate_restart(
    run: SyncRun, sync_registry: SyncRegistry = registry
) -> ManualSyncEstimate:
    """Price restarting ``run``: only the resources it did not finish.

    An upper bound, because units already finished inside the failing resource
    are skipped and the registry cannot price them one by one.
    """
    headroom = backfill.quota_headroom()
    calls = sum(
        sync_registry.calls_for(name, run.season, run.week)
        for name in remaining_resources(run, sync_registry)
    )
    return ManualSyncEstimate(
        season=run.season,
        week=run.week,
        calls=calls + backfill.SNAPSHOT_CALLS,
        spendable=headroom.spendable,
        used=headroom.used,
        limit=headroom.limit,
    )


def start_restart(run: SyncRun) -> None:
    """Hand a restart of the failed ``run`` to the worker.

    Raises:
        SyncBusyError: If a run is already in progress.
        ValueError: If ``run`` cannot be restarted (see ``is_restartable``).
    """
    if not is_restartable(run):
        raise ValueError(f"Sync run {run.pk} cannot be restarted")
    _ensure_idle()
    restart_sync_task.enqueue(run_id=run.pk)
    logger.info("Restart of sync run %s enqueued", run.pk)
