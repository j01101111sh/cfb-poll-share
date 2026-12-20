"""Start the first sync by itself once a CFBD key is set.

A fresh install has no data. The first time a key is usable and nothing has
ever been synced, this loads the current season (and ``CFBD_BACKFILL_SEASONS - 1``
earlier ones) so the site is not empty. It logs the call estimate before the
first call.
"""

import logging
from datetime import date

from core.services import runtime_settings
from stats.models import SyncRun
from stats.services import sync_log
from stats.services.season import current_season
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import SyncRegistry, registry

logger = logging.getLogger(__name__)


def seasons_to_sync(today: date | None = None) -> list[int]:
    """Return the seasons the first sync loads, the current one first."""
    latest = current_season(today)
    count = runtime_settings.get_int("CFBD_BACKFILL_SEASONS")
    return [latest - offset for offset in range(count)]


def estimate_calls(seasons: int, sync_registry: SyncRegistry = registry) -> int:
    """Return the CFBD calls the first sync makes for ``seasons`` seasons.

    Counts each resource's season calls, plus one ``/info`` quota snapshot
    after each run.
    """
    return seasons * (sync_registry.season_calls() + 1)


def should_start() -> bool:
    """Return whether the first sync is due: a key, syncs on, and no run ever."""
    if not runtime_settings.get_bool("SYNC_ENABLED"):
        return False
    if not runtime_settings.get_str("CFBD_API_KEY"):
        return False
    return not SyncRun.objects.exists()


def start_first_sync_if_due(today: date | None = None) -> list[SyncRun]:
    """Run the first sync when it is due; return the runs, or nothing.

    The current season runs as a full sync and older ones as backfills, newest
    first, so the data people look at arrives first. A failed run stops the
    rest; it is resumed by the next sync of that season. Because any run
    (even a failed one) ends the "first", a failing key is not retried here.
    """
    if not should_start():
        return []
    seasons = seasons_to_sync(today)
    logger.info(
        "First sync starting for seasons %s: about %d CFBD calls from the "
        "monthly quota",
        ", ".join(str(season) for season in seasons),
        estimate_calls(len(seasons)),
    )
    runs: list[SyncRun] = []
    tracker = sync_log.PlanTracker("First sync", len(seasons))
    for index, season in enumerate(seasons):
        kind = SyncRun.Kind.FULL if index == 0 else SyncRun.Kind.BACKFILL
        try:
            with tracker.season_scope(season, index + 1):
                run = run_sync(kind, season)
        except SyncAlreadyRunningError:
            logger.info("First sync deferred: another sync is running")
            break
        runs.append(run)
        if run.status != SyncRun.Status.SUCCEEDED:
            break
    return runs
