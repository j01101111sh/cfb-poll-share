"""Data for the operations dashboard's "Pick locking" panel.

Reads only the database: the sweep records, the scheduler's state and the
missed locks. It never runs a sweep.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.urls import reverse

from core.models import ScheduleState
from predictions.models import LockSweepRun, MissedLock

SWEEP_JOB_NAME = "predictions.lock_sweep"
# A sweep is stale once this many intervals pass without a new one finishing.
STALE_AFTER_INTERVALS = 3
MISSED_WINDOW = timedelta(days=7)
MISSED_ROW_LIMIT = 20


@dataclass(frozen=True, slots=True, kw_only=True)
class MissedLockRow:
    """One missed lock, as the panel lists it."""

    model: str
    game: str
    game_url: str
    kickoff: datetime | None
    deadline: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class LockPanel:
    """The last sweep, the next one and this week's missed locks."""

    last_sweep: LockSweepRun | None
    next_sweep_at: datetime | None
    interval_minutes: int
    stale_after_minutes: int
    stale: bool
    missed_total: int
    missed: tuple[MissedLockRow, ...]

    @property
    def warning(self) -> bool:
        """Return whether the panel should show its warning state."""
        return (
            self.stale
            or self.missed_total > 0
            or (self.last_sweep is not None and self.last_sweep.failed_models > 0)
        )


def build_lock_panel(now: datetime) -> LockPanel:
    """Build the panel as of ``now``; the query count does not depend on the data."""
    interval = settings.LOCK_SWEEP_INTERVAL_MINUTES
    stale_after = interval * STALE_AFTER_INTERVALS
    last = LockSweepRun.objects.first()
    state = ScheduleState.objects.filter(name=SWEEP_JOB_NAME).first()
    recent = MissedLock.objects.filter(deadline__gte=now - MISSED_WINDOW)
    rows = tuple(
        MissedLockRow(
            model=missed.model.name,
            game=str(missed.game),
            game_url=reverse("stats:game-page", args=[missed.game_id]),
            kickoff=missed.game.start_date,
            deadline=missed.deadline,
        )
        for missed in recent.select_related(
            "model", "game__home_team_season__team", "game__away_team_season__team"
        ).order_by("-deadline", "-id")[:MISSED_ROW_LIMIT]
    )
    return LockPanel(
        last_sweep=last,
        next_sweep_at=None if state is None else state.next_run_at,
        interval_minutes=interval,
        stale_after_minutes=stale_after,
        # Never having swept is not stale: a fresh install has nothing to lock.
        stale=last is not None
        and now - last.finished_at > timedelta(minutes=stale_after),
        missed_total=recent.count(),
        missed=rows,
    )
