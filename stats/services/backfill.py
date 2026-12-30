"""Plan and run an opt-in historical backfill.

Extra seasons cost CFBD calls from the monthly quota, so a backfill is priced
before it runs. ``build_plan`` lists the calls each resource makes for each
season beside the quota left to spend; ``run_backfill`` runs the plan season by
season and stops before the reserve kept for locking and grading (the calls
above ``QUOTA_PAUSE_PERCENT``). The admin wizard reuses both.
"""

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

from django.utils import timezone

from core.services import runtime_settings
from stats.models import SyncRun
from stats.services import quota_monitor, sync_log
from stats.services.season import current_season
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import SyncRegistry, registry

logger = logging.getLogger(__name__)

# CFBD has no useful data before this; it also stops typos like 22 or 20222.
MIN_SEASON = 2000
# One ``/info`` quota snapshot may follow each season's run.
SNAPSHOT_CALLS = 1

_RANGE = re.compile(r"^(\d{4})-(\d{4})$")


class SeasonSpecError(ValueError):
    """The seasons argument is not a valid list of seasons."""


@dataclass(frozen=True, slots=True)
class ResourceCost:
    """CFBD calls one resource makes for one season."""

    resource: str
    calls: int
    # True when an interrupted earlier run already finished it.
    done: bool


@dataclass(frozen=True, slots=True)
class SeasonPlan:
    """What a backfill does for one season."""

    season: int
    # True when a full or backfill run already loaded the whole season.
    loaded: bool
    resources: tuple[ResourceCost, ...]

    @property
    def calls(self) -> int:
        """Calls still to make, including the quota snapshot; 0 if loaded."""
        if self.loaded:
            return 0
        pending = sum(cost.calls for cost in self.resources if not cost.done)
        return pending + SNAPSHOT_CALLS


@dataclass(frozen=True, slots=True)
class BackfillPlan:
    """The priced plan: seasons newest first, and the quota it draws on."""

    seasons: tuple[SeasonPlan, ...]
    used: int
    limit: int
    # Calls usable before the reserve: ``limit * QUOTA_PAUSE_PERCENT / 100 - used``.
    spendable: int

    @property
    def total_calls(self) -> int:
        """Calls the whole plan makes."""
        return sum(season.calls for season in self.seasons)

    @property
    def remaining(self) -> int:
        """Calls left this month, reserve included."""
        return max(self.limit - self.used, 0)

    @property
    def reserve(self) -> int:
        """Calls kept back for locking and grading."""
        return self.remaining - self.spendable

    @property
    def fits(self) -> bool:
        """Whether every season can finish without touching the reserve."""
        return self.total_calls <= self.spendable


def parse_seasons(spec: str, today: date | None = None) -> list[int]:
    """Parse ``2022-2025`` or ``2021,2023-2024`` into seasons, newest first.

    Raises:
        SeasonSpecError: For bad syntax, a season before ``MIN_SEASON``, or one
            after the current season.
    """
    latest = current_season(today)
    seasons: set[int] = set()
    for part in (item.strip() for item in spec.split(",")):
        if match := _RANGE.match(part):
            low, high = int(match[1]), int(match[2])
            if low > high:
                raise SeasonSpecError(f"{part!r} runs backwards")
            seasons.update(range(low, high + 1))
        elif part.isdecimal() and len(part) == 4:
            seasons.add(int(part))
        else:
            raise SeasonSpecError(f"{part!r} is not a season or a range like 2022-2025")
    for season in seasons:
        if not MIN_SEASON <= season <= latest:
            raise SeasonSpecError(
                f"{season} is outside {MIN_SEASON} to {latest} (the current season)"
            )
    return sorted(seasons, reverse=True)


@dataclass(frozen=True, slots=True)
class _SeasonRuns:
    """What the stored season syncs say about one season."""

    loaded: bool = False
    # Resources an interrupted backfill finished; empty when loaded.
    finished: frozenset[str] = frozenset()
    latest_backfill: SyncRun | None = None


def _season_runs(seasons: Sequence[int]) -> dict[int, _SeasonRuns]:
    """Return each season's state from its runs, in one query."""
    kinds = (SyncRun.Kind.FULL, SyncRun.Kind.BACKFILL)
    runs: dict[int, list[SyncRun]] = {season: [] for season in seasons}
    # The model orders newest first.
    for run in SyncRun.objects.filter(
        season__in=seasons, week__isnull=True, kind__in=kinds
    ).only("season", "kind", "status", "completed_resources"):
        runs[run.season].append(run)
    states: dict[int, _SeasonRuns] = {}
    for season, season_runs in runs.items():
        loaded = any(r.status == SyncRun.Status.SUCCEEDED for r in season_runs)
        latest = next((r for r in season_runs if r.kind == SyncRun.Kind.BACKFILL), None)
        failed = latest is not None and latest.status == SyncRun.Status.FAILED
        finished = (
            frozenset(latest.completed_resources)
            if latest is not None and failed and not loaded
            else frozenset()
        )
        states[season] = _SeasonRuns(loaded, finished, latest)
    return states


@dataclass(frozen=True, slots=True)
class QuotaHeadroom:
    """This month's quota and the part that may be spent before the reserve."""

    used: int
    limit: int
    spendable: int


def quota_headroom() -> QuotaHeadroom:
    """Return the quota used, the limit and the calls usable before the reserve."""
    status = quota_monitor.budget_status(timezone.now())
    pause = runtime_settings.get_int("QUOTA_PAUSE_PERCENT")
    spendable = max(status.limit * pause // 100 - status.used, 0)
    return QuotaHeadroom(used=status.used, limit=status.limit, spendable=spendable)


def _is_partial(
    resources: Sequence[str] | None, sync_registry: SyncRegistry
) -> Sequence[str] | None:
    """Return ``resources`` if it is a strict subset of the registry, else None.

    Picking every resource is the same as a full backfill.
    """
    if resources is None:
        return None
    chosen = sync_registry.ordered(resources)
    return None if len(chosen) == len(sync_registry.names()) else chosen


def build_plan(
    seasons: Sequence[int],
    sync_registry: SyncRegistry = registry,
    resources: Sequence[str] | None = None,
) -> BackfillPlan:
    """Price a backfill of ``seasons`` against this month's quota.

    Seasons already loaded cost nothing; a season whose backfill was
    interrupted costs only the resources it has not finished. With only some
    ``resources`` picked, the plan prices just those and never treats a season
    as loaded, because a partial run does not make a season whole.
    """
    headroom = quota_headroom()
    partial = _is_partial(resources, sync_registry)
    names = sync_registry.ordered(partial)
    ordered = sorted(set(seasons), reverse=True)
    states = {} if partial is not None else _season_runs(ordered)
    plans: list[SeasonPlan] = []
    for season in ordered:
        state = states.get(season, _SeasonRuns())
        costs = tuple(
            ResourceCost(
                name, sync_registry.calls_for(name, season), name in state.finished
            )
            for name in names
        )
        plans.append(SeasonPlan(season=season, loaded=state.loaded, resources=costs))
    return BackfillPlan(
        seasons=tuple(plans),
        used=headroom.used,
        limit=headroom.limit,
        spendable=headroom.spendable,
    )


@dataclass(slots=True)
class BackfillResult:
    """How far a backfill got."""

    ran: list[SyncRun] = field(default_factory=list)
    skipped_loaded: list[int] = field(default_factory=list)
    # Why it stopped early, or empty if every season finished.
    stopped: str = ""


def run_backfill(
    seasons: Sequence[int],
    resources: Sequence[str] | None = None,
    on_update: Callable[[SyncRun], None] | None = None,
) -> BackfillResult:
    """Run the backfill, newest season first, stopping before the reserve.

    Each season is priced again right before it starts, so calls made by other
    syncs meanwhile count. A season that cannot finish within the spendable
    quota is not started at all, which leaves its data whole rather than half
    loaded. A failed run stops the rest; running again resumes it, skipping the
    resources it finished. Picking only some ``resources`` runs those as
    incremental runs, so the season is not recorded as fully loaded.
    ``on_update`` is called as each run starts and after each resource, for
    progress display; it never makes CFBD calls itself.
    """
    partial = _is_partial(resources, registry)
    kind = SyncRun.Kind.INCREMENTAL if partial is not None else SyncRun.Kind.BACKFILL
    result = BackfillResult()
    ordered = sorted(set(seasons), reverse=True)
    tracker = sync_log.PlanTracker("Backfill", len(ordered))
    for index, season in enumerate(ordered, start=1):
        plan = build_plan([season], resources=partial)
        if plan.seasons[0].loaded:
            result.skipped_loaded.append(season)
            tracker.skipped += 1
            logger.info(
                "Backfill: season %d (%d of %d) already loaded, skipped",
                season,
                index,
                len(ordered),
            )
            continue
        if not plan.fits:
            result.stopped = (
                f"Season {season} needs {plan.total_calls} calls but only "
                f"{plan.spendable} fit before the reserve"
            )
            logger.warning("Backfill stopped: %s", result.stopped)
            break
        try:
            with tracker.season_scope(season, index):
                run = run_sync(kind, season, resources=partial, on_update=on_update)
        except SyncAlreadyRunningError:
            result.stopped = "Another sync is running; try again when it finishes"
            logger.info("Backfill deferred: another sync is running")
            break
        result.ran.append(run)
        if run.status != SyncRun.Status.SUCCEEDED:
            result.stopped = f"Season {season} failed: {run.error}"
            break
    return result


@dataclass(frozen=True, slots=True)
class SeasonProgress:
    """Where one season of a backfill stands."""

    season: int
    state: str
    finished_resources: tuple[str, ...]
    total_resources: int


def progress(
    seasons: Sequence[int], sync_registry: SyncRegistry = registry
) -> list[SeasonProgress]:
    """Report each season's state: loaded, running, failed (resumable) or pending."""
    total = len(sync_registry.names())
    rows: list[SeasonProgress] = []
    ordered = sorted(set(seasons), reverse=True)
    for season, runs in _season_runs(ordered).items():
        latest, finished = runs.latest_backfill, runs.finished
        if runs.loaded:
            state = "loaded"
        elif latest is not None and latest.status == SyncRun.Status.RUNNING:
            state = "running"
            finished = frozenset(latest.completed_resources)
        elif finished:
            state = "failed"
        else:
            state = "pending"
        rows.append(SeasonProgress(season, state, tuple(sorted(finished)), total))
    return rows


@dataclass(frozen=True, slots=True)
class BackfillProgress:
    """How far a backfill of several seasons has got, read from ``SyncRun``."""

    done: int
    total: int
    # The resource running now as ``season resource``, or empty if none is.
    current: str
    seasons_done: int
    seasons_total: int

    @property
    def percent(self) -> int:
        """Whole percent finished; 100 when there is nothing to do."""
        return 100 if self.total == 0 else min(100, 100 * self.done // self.total)


def backfill_progress(
    seasons: Sequence[int], sync_registry: SyncRegistry = registry
) -> BackfillProgress:
    """Count resources finished across ``seasons`` from their ``SyncRun`` rows.

    A loaded season counts as fully done. Reads only the database, so showing
    it never calls CFBD.
    """
    names = sync_registry.names()
    rows = progress(seasons, sync_registry)
    done = 0
    current = ""
    seasons_done = 0
    for row in rows:
        if row.state == "loaded":
            done += len(names)
            seasons_done += 1
            continue
        done += len(row.finished_resources)
        if row.state == "running" and not current:
            left = [n for n in names if n not in row.finished_resources]
            current = f"{row.season} {left[0]}" if left else f"{row.season}"
    return BackfillProgress(
        done=done,
        total=len(names) * len(rows),
        current=current,
        seasons_done=seasons_done,
        seasons_total=len(rows),
    )
