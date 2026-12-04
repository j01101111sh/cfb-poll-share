"""Recent sync runs, shaped for the operations dashboard."""

from dataclasses import dataclass
from datetime import timedelta

from stats.models import SyncRun

RECENT_RUN_LIMIT = 10


@dataclass(frozen=True, slots=True, kw_only=True)
class RunRow:
    """One run with its derived duration."""

    run: SyncRun
    # None while the run is still going, or if it never recorded an end.
    duration: timedelta | None


def recent_runs(limit: int = RECENT_RUN_LIMIT) -> list[RunRow]:
    """Return the newest ``limit`` runs, newest first."""
    return [
        RunRow(
            run=run,
            duration=None
            if run.finished_at is None
            else run.finished_at - run.started_at,
        )
        for run in SyncRun.objects.all()[:limit]
    ]


def format_duration(duration: timedelta | None) -> str:
    """Return ``1h 02m``, ``3m 05s`` or ``12s``; an em dash when unknown."""
    if duration is None:
        return "—"
    seconds = max(int(duration.total_seconds()), 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def describe_run_scope(run: SyncRun) -> str:
    """Return the run's kind and scope, such as ``Incremental 2026 wk 5``."""
    scope = f"{run.season}" + (f" wk {run.week}" if run.week is not None else "")
    return f"{run.get_kind_display()} {scope}"
