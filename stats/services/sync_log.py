"""Progress context for sync log lines.

A backfill or first sync runs many seasons and resources, and the per-table
upsert lines say nothing about where in the run they belong. ``PlanTracker``
records the position in a multi-season plan and ``resource_scope`` records the
season and resource being synced, both in context variables, so log lines can
say where the run is without threading arguments through every sync. Output is
plain text for ``logging``; the terminal bar in ``core.services.progress_bar``
is separate. Nothing here calls CFBD.
"""

import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from core.services.progress_bar import eta_seconds, format_duration

logger = logging.getLogger(__name__)

# What the sync is working on now, e.g. ``season 2023 (3 of 10), games``.
_scope: ContextVar[str] = ContextVar("sync_log_scope", default="")
_tracker: ContextVar[PlanTracker | None] = ContextVar("sync_log_tracker", default=None)


@dataclass(slots=True)
class PlanTracker:
    """Position in a plan of several seasons, with the time since it began."""

    name: str
    total: int
    clock: Callable[[], float] = time.monotonic
    index: int = 0
    season: int = 0
    # Seasons passed over without work, so they do not skew the ETA.
    skipped: int = 0
    _started: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        """Start the plan clock."""
        self._started = self.clock()

    @property
    def position(self) -> str:
        """Return ``3 of 10`` for the season in progress."""
        return f"{self.index} of {self.total}"

    def timing(self, resources_done: int, resources_total: int) -> str:
        """Return ``elapsed 12s, about 40s left`` across the whole plan."""
        elapsed = self.clock() - self._started
        ran_before = self.index - 1 - self.skipped
        done = ran_before * resources_total + resources_done
        total = (self.total - self.skipped) * resources_total
        eta = eta_seconds(done, total, elapsed)
        text = f"elapsed {format_duration(elapsed)}"
        if eta is not None and done < total:
            text += f", about {format_duration(eta)} left"
        return text

    @contextmanager
    def season_scope(self, season: int, index: int) -> Generator[None]:
        """Log the start and end of ``season``, the ``index``-th (from 1)."""
        self.index, self.season = index, season
        logger.info("%s: season %d (%s) started", self.name, season, self.position)
        token = _tracker.set(self)
        try:
            yield
        except BaseException:
            logger.info("%s: season %d (%s) stopped", self.name, season, self.position)
            raise
        else:
            logger.info("%s: season %d (%s) finished", self.name, season, self.position)
        finally:
            _tracker.reset(token)


def current_scope() -> str:
    """Return the season and resource being synced, or empty outside a sync."""
    return _scope.get()


@contextmanager
def resource_scope(season: int, resource: str) -> Generator[None]:
    """Mark ``resource`` of ``season`` as running, for upsert log lines."""
    tracker = _tracker.get()
    place = f" ({tracker.position})" if tracker else ""
    token = _scope.set(f"season {season}{place}, {resource}")
    try:
        yield
    finally:
        _scope.reset(token)


def log_resource_done(
    run_id: int, season: int, resource: str, done: int, total: int
) -> None:
    """Log that ``resource`` finished, as ``done`` of ``total`` in its season."""
    tracker = _tracker.get()
    if tracker is None:
        logger.info(
            "Sync run %s season %d: %s done, %d of %d resources",
            run_id,
            season,
            resource,
            done,
            total,
        )
        return
    logger.info(
        "%s %d (%s): %s done, %d of %d resources (%s)",
        tracker.name,
        season,
        tracker.position,
        resource,
        done,
        total,
        tracker.timing(done, total),
    )
