"""Run every resource sync the same way and record it in ``SyncRun``.

Resources run in dependency order under a database advisory lock. Each finished
resource is saved on the run, so when one fails the next call for the same
scope starts a new run that skips the finished resources and resumes at the
one that failed.
"""

import copy
import logging
from collections.abc import Callable, Sequence

from django.urls import reverse
from django.utils import timezone

from accounts.models import NotificationKind
from accounts.services.notifications import notify_staff
from core.services import runtime_settings
from stats.models import ApiCallLog, SyncRun
from stats.services import quota_monitor, sync_log
from stats.services.cfbd_client import ResponseSource, build_client
from stats.services.data_quality import run_quality_checks
from stats.services.sync_lock import sync_lock
from stats.services.sync_registry import SyncContext, SyncRegistry, registry
from stats.signals import sync_completed

logger = logging.getLogger(__name__)

# Error text of a run that staff stopped.
CANCELLED_ERROR = "Cancelled by staff"
# Longest error text kept on a run.
_MAX_ERROR_LENGTH = 2000


class SyncCancelledError(Exception):
    """Staff asked for the run to stop; raised between resources."""


type ClientFactory = Callable[[int], ResponseSource]
# Told about the run when it starts and after each finished resource.
type RunObserver = Callable[[SyncRun], None]


def _default_client(run_id: int) -> ResponseSource:
    """Build the real CFBD client, stamping its calls with ``run_id``."""
    return build_client(sync_run_id=run_id)


def run_sync(
    kind: SyncRun.Kind,
    season: int,
    week: int | None = None,
    *,
    resources: Sequence[str] | None = None,
    sync_registry: SyncRegistry = registry,
    client_factory: ClientFactory = _default_client,
    on_update: RunObserver | None = None,
    scheduled: bool = False,
) -> SyncRun:
    """Run the registered resource syncs for a season (and week) once.

    If the latest run for the same kind, season and week failed, this run
    resumes it: resources the failed run finished are skipped. A failure is
    recorded on the returned run (status ``failed``) rather than raised.

    Args:
        kind: Why the sync is running.
        season: The season to sync.
        week: One week, or None for the whole season.
        resources: Only these resources, or None for every registered one.
        sync_registry: The registry to run from.
        client_factory: Builds the CFBD client from the run's id.
        on_update: Called with the run when it starts and after each resource,
            for progress display. A failing observer never fails the sync.
        scheduled: True for a run the scheduler started. Staff are told such a
            run finished only when ``NOTIFY_SYNC_SCHEDULED_COMPLETIONS`` is on.

    Raises:
        SyncAlreadyRunningError: If another sync holds the lock.
        KeyError: If ``resources`` names an unregistered resource.
    """
    order = sync_registry.ordered(resources)
    with sync_lock():
        previous = _close_interrupted(kind, season, week)
        run = SyncRun.objects.create(
            kind=kind,
            season=season,
            week=week,
            started_at=timezone.now(),
            resumed_from=previous,
            completed_resources=list(previous.completed_resources) if previous else [],
            weeks_touched=list(previous.weeks_touched) if previous else [],
            # Units that finished stay finished; failed ones start over.
            completed_units=copy.deepcopy(previous.completed_units) if previous else {},
            requested_resources=None if resources is None else list(resources),
        )
        logger.info("Sync run %s started: %s", run.pk, run)
        _execute(run, order, sync_registry, client_factory, on_update)
    if run.status == SyncRun.Status.SUCCEEDED:
        _announce(run)
        _alert_completed(run, scheduled=scheduled)
    return run


def _close_interrupted(
    kind: SyncRun.Kind, season: int, week: int | None
) -> SyncRun | None:
    """Fail runs left ``running`` by a dead process and return the run to resume.

    Holding the lock proves no other sync is alive, so a ``running`` row can
    only be debris. The result is the latest run for this scope if it failed.
    """
    now = timezone.now()
    SyncRun.objects.filter(status=SyncRun.Status.RUNNING).update(
        status=SyncRun.Status.FAILED,
        finished_at=now,
        error="Interrupted: the process stopped before the run finished",
    )
    latest = SyncRun.objects.filter(kind=kind, season=season, week=week).first()
    if latest is not None and latest.status == SyncRun.Status.FAILED:
        return latest
    return None


def _execute(
    run: SyncRun,
    order: list[str],
    sync_registry: SyncRegistry,
    client_factory: ClientFactory,
    on_update: RunObserver | None = None,
) -> None:
    """Run each pending resource, saving progress after every one."""
    weeks = set(run.weeks_touched)
    _notify(on_update, run)
    try:
        with client_factory(run.pk) as client:
            context = SyncContext(
                run=run, client=client, season=run.season, week=run.week
            )
            for name in order:
                if name in run.completed_resources:
                    logger.info("Sync run %s skips finished resource %s", run.pk, name)
                    continue
                _raise_if_cancelled(run)
                run.failed_resource = name
                spec = sync_registry.get(name)
                # Raises when the budget is at the pause threshold, so the run
                # fails here and a later run resumes at this resource.
                # Re-deriving reads the archive and makes no CFBD calls.
                if run.kind != SyncRun.Kind.REDERIVE:
                    quota_monitor.ensure_budget(essential=spec.essential)
                with sync_log.resource_scope(run.season, name):
                    result = spec.sync(context)
                run.failed_resource = ""
                run.rows_upserted += result.rows_upserted
                weeks |= result.weeks
                run.completed_resources = [*run.completed_resources, name]
                run.weeks_touched = sorted(weeks)
                _save(run)
                _notify(on_update, run)
                sync_log.log_resource_done(
                    run.pk,
                    run.season,
                    name,
                    len(run.completed_resources),
                    len(order),
                )
    except SyncCancelledError:
        # Not a failure of any resource, so nothing is named as failed; a later
        # run of the same scope resumes after the resources that finished.
        logger.info("Sync run %s cancelled by staff", run.pk)
        run.failed_resource = ""
        run.status = SyncRun.Status.FAILED
        run.error = CANCELLED_ERROR
    except Exception as error:
        # Includes quota and configuration errors; the run records them all.
        logger.exception("Sync run %s failed at %r", run.pk, run.failed_resource)
        run.status = SyncRun.Status.FAILED
        run.error = f"{type(error).__name__}: {error}"[:_MAX_ERROR_LENGTH]
    else:
        run.status = SyncRun.Status.SUCCEEDED
        run.error = ""
    run.finished_at = timezone.now()
    _save(run)
    logger.info("Sync run %s finished: %s", run.pk, run)
    if run.status == SyncRun.Status.FAILED and run.error != CANCELLED_ERROR:
        _alert_failed(run)
    _check_quality(run)
    if run.kind != SyncRun.Kind.REDERIVE:
        _snapshot_quota(run, client_factory)


def _alert_failed(run: SyncRun) -> None:
    """Tell staff a run failed; a failure here never changes the run."""
    try:
        notify_staff(
            NotificationKind.SYNC_FAILED,
            title=f"Data sync failed at {run.failed_resource or 'startup'}",
            body=run.error[:300],
            # The run page lists the API calls and responses behind the error.
            link=reverse("core:ops-sync-run", args=[run.pk]),
            dedupe_key=f"sync-failed:{run.pk}",
        )
    except Exception:
        logger.warning("Failed-sync alert for run %s failed", run.pk, exc_info=True)


def _alert_completed(run: SyncRun, *, scheduled: bool) -> None:
    """Tell staff a run finished; a failure here never changes the run."""
    try:
        if scheduled and not runtime_settings.get_bool(
            "NOTIFY_SYNC_SCHEDULED_COMPLETIONS"
        ):
            return
        scope = f"{run.season}" if run.week is None else f"{run.season} week {run.week}"
        findings = sum(count for count in run.quality_summary.values() if count > 0)
        notify_staff(
            NotificationKind.SYNC_COMPLETED,
            title=f"{run.get_kind_display()} sync of {scope} finished",
            body=(
                f"{run.rows_upserted} rows written, {run.calls_used} API calls, "
                f"{findings} data quality findings."
            ),
            link=reverse("core:ops-sync-run", args=[run.pk]),
            dedupe_key=f"sync-completed:{run.pk}",
        )
    except Exception:
        logger.warning("Completed-sync alert for run %s failed", run.pk, exc_info=True)


def _notify(on_update: RunObserver | None, run: SyncRun) -> None:
    """Tell the observer about ``run``; a failure here never changes the run."""
    if on_update is None:
        return
    try:
        on_update(run)
    except Exception:
        # Progress display is cosmetic and must not fail a sync.
        logger.warning("Progress observer for run %s failed", run.pk, exc_info=True)


def _raise_if_cancelled(run: SyncRun) -> None:
    """Raise ``SyncCancelledError`` if staff asked to stop this run."""
    flagged = SyncRun.objects.filter(pk=run.pk, cancel_requested=True).exists()
    if flagged:
        run.cancel_requested = True
        raise SyncCancelledError


def _check_quality(run: SyncRun) -> None:
    """Check the stored data after a run; a failure here never changes the run."""
    try:
        run_quality_checks(run)
    except Exception:
        # Findings are advisory (E5-17), so they must never fail a sync.
        logger.warning("Data quality checks after run %s failed", run.pk, exc_info=True)


def _snapshot_quota(run: SyncRun, client_factory: ClientFactory) -> None:
    """Record the quota after a run; a failure here never changes the run."""
    try:
        with client_factory(run.pk) as client:
            quota_monitor.snapshot_after_sync(client, run)
    except Exception:
        # Best effort: the quota may be spent or the key unset.
        logger.warning("Quota snapshot after sync run %s failed", run.pk, exc_info=True)


def _save(run: SyncRun) -> None:
    """Save the run with its current call count."""
    run.calls_used = ApiCallLog.objects.filter(sync_run=run).count()
    # Never write ``cancel_requested``: staff may set it while a resource runs,
    # and saving this stale copy would erase the request.
    fields = [
        field.name
        for field in SyncRun._meta.concrete_fields
        if field.name not in {"id", "cancel_requested"}
    ]
    run.save(update_fields=fields)


def _announce(run: SyncRun) -> None:
    """Send ``sync_completed``; a failing receiver never fails the sync."""
    for receiver, response in sync_completed.send_robust(
        sender=SyncRun, run=run, season=run.season, weeks=list(run.weeks_touched)
    ):
        if isinstance(response, Exception):
            logger.error(
                "sync_completed receiver %r failed", receiver, exc_info=response
            )
