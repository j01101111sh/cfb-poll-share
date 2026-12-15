"""How many CFBD calls a sync run has made and how many it expects to make.

``SyncRun.calls_used`` is only saved when a resource finishes, so a long
resource (per-game efficiency makes one call per game) would show 0 while it
works. A running run is counted from its ``ApiCallLog`` rows instead, which
are written as each call is made. The expected total is the registry estimate
for the run's scope; it is shown until the run finishes, then the real count
is all that matters.
"""

import logging
from dataclasses import dataclass

from stats.models import ApiCallLog, SyncRun
from stats.services import backfill
from stats.services.sync_registry import SyncRegistry, registry

logger = logging.getLogger(__name__)

__all__ = ["RunProgress", "run_progress"]


@dataclass(frozen=True, slots=True)
class RunProgress:
    """Calls a run has made, and the estimated total while it is running."""

    calls_made: int
    # None once the run has finished: the estimate no longer matters.
    calls_expected: int | None


def run_progress(run: SyncRun, sync_registry: SyncRegistry = registry) -> RunProgress:
    """Return the live call count of ``run`` and, while it runs, the expected total."""
    if run.status != SyncRun.Status.RUNNING:
        return RunProgress(calls_made=run.calls_used, calls_expected=None)
    made = ApiCallLog.objects.filter(sync_run=run).count()
    try:
        names = sync_registry.ordered(run.requested_resources)
        expected = (
            sum(sync_registry.calls_for(n, run.season, run.week) for n in names)
            + backfill.SNAPSHOT_CALLS
        )
    except KeyError, ValueError:
        # A resource since removed from the registry: show the count alone.
        logger.warning("Cannot estimate calls for sync run %s", run.pk, exc_info=True)
        return RunProgress(calls_made=made, calls_expected=None)
    # An estimate is an upper-ish guess; never show fewer than already made.
    return RunProgress(calls_made=made, calls_expected=max(expected, made))
