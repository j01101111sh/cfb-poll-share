"""The data coverage grid on the sync and backfill page.

Reads only ``SyncRun`` rows (never CFBD): for each season and each registered
resource, is the data complete, being fetched right now, or not started?
"""

from dataclasses import dataclass
from enum import StrEnum

from stats.models import SyncRun
from stats.services.season import current_season
from stats.services.sync_registry import registry

# Runs that load whole-season data. Game status runs only refresh scores.
DATA_KINDS = (
    SyncRun.Kind.FULL,
    SyncRun.Kind.INCREMENTAL,
    SyncRun.Kind.BACKFILL,
    SyncRun.Kind.REDERIVE,
)


class CellState(StrEnum):
    """Where one resource stands for one season."""

    COMPLETE = "complete"
    RUNNING = "running"
    NOT_STARTED = "not_started"


@dataclass(frozen=True, slots=True)
class CoverageRow:
    """One data type across every season of the grid."""

    resource: str
    cells: tuple[CellState, ...]


@dataclass(frozen=True, slots=True)
class CoverageGrid:
    """Seasons across the top and data types down the side."""

    seasons: tuple[int, ...]
    rows: tuple[CoverageRow, ...]


def coverage_grid() -> CoverageGrid:
    """Build the grid from the sync ledger.

    A resource is complete for a season once any whole-season data run has
    finished it, even if that run failed later on (the ledger keeps what each
    run completed). It is running when a run in progress has it next. The
    seasons are every season with a run, plus the current one, oldest first.
    """
    names = registry.names()
    runs = list(SyncRun.objects.filter(kind__in=DATA_KINDS, week__isnull=True))
    seasons = tuple(sorted({run.season for run in runs} | {current_season()}))
    complete: dict[int, set[str]] = {season: set() for season in seasons}
    running: dict[int, set[str]] = {season: set() for season in seasons}
    for run in runs:
        complete[run.season].update(run.completed_resources)
    for run in runs:
        if run.status != SyncRun.Status.RUNNING:
            continue
        # The orchestrator works through resources in order, so the first one
        # the run has not finished is the one it is fetching now.
        pending = [name for name in names if name not in run.completed_resources]
        if pending:
            running[run.season].add(pending[0])
    rows = tuple(
        CoverageRow(
            resource=name,
            cells=tuple(_state(name, complete[s], running[s]) for s in seasons),
        )
        for name in names
    )
    return CoverageGrid(seasons=seasons, rows=rows)


def _state(name: str, complete: set[str], running: set[str]) -> CellState:
    """Return the state of ``name`` given the season's finished and running sets."""
    if name in complete:
        return CellState.COMPLETE
    if name in running:
        return CellState.RUNNING
    return CellState.NOT_STARTED
