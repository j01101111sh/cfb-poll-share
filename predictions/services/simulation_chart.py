"""Estimated versus actual margin by week for a simulation (#521).

One point per week: the mean margin the model estimated against the mean margin
the games finished with (both home minus away), over the games that are final,
rated and not tied. A week is a better x-axis than a game: a season has
hundreds of games, and the weekly means show whether the model ran hot or cold
as the frozen rating aged. The same numbers are in a table beside the chart.
"""

from collections import defaultdict
from dataclasses import dataclass

from core.services.tables import Column, Table, build_table
from predictions.services.simulation_grading import SimulationReport

_COLUMNS = (
    Column(label="Week", frozen=True),
    Column(label="Games", numeric=True),
    Column(label="Estimated margin", numeric=True),
    Column(label="Actual margin", numeric=True),
    Column(label="Straight up", numeric=True),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SimulationChart:
    """The chart payload and the accessible table with the same numbers."""

    labels: tuple[str, ...]
    estimated: tuple[float, ...]
    actual: tuple[float, ...]
    table: Table

    @property
    def chart(self) -> dict[str, object]:
        """Return the JSON the chart script reads (labels and two series)."""
        return {
            "labels": list(self.labels),
            "series": [
                {"label": "Estimated margin", "data": list(self.estimated)},
                {"label": "Actual margin", "data": list(self.actual)},
            ],
        }


def build_simulation_chart(report: SimulationReport) -> SimulationChart | None:
    """Return weekly means, or None when no game has both an estimate and a result."""
    by_week: defaultdict[int, list[tuple[float, int, bool]]] = defaultdict(list)
    for row in report.rows:
        estimate = row.game.estimate
        actual = row.final_margin
        if estimate is None or actual is None or actual == 0:
            continue
        by_week[row.game.week].append((estimate.margin, actual, row.correct is True))
    if not by_week:
        return None
    weeks = sorted(by_week)
    labels = tuple(f"Wk {week}" for week in weeks)
    estimated = tuple(
        round(sum(g[0] for g in by_week[w]) / len(by_week[w]), 1) for w in weeks
    )
    actual = tuple(
        round(sum(g[1] for g in by_week[w]) / len(by_week[w]), 1) for w in weeks
    )
    rows = [
        (
            labels[i],
            len(by_week[w]),
            f"{estimated[i]:+.1f}",
            f"{actual[i]:+.1f}",
            f"{100 * sum(g[2] for g in by_week[w]) / len(by_week[w]):.1f}%",
        )
        for i, w in enumerate(weeks)
    ]
    table = build_table(
        caption="Estimated and actual margin by week (home minus away)",
        columns=_COLUMNS,
        rows=rows,
        table_id="simulation-chart-table",
    )
    return SimulationChart(
        labels=labels, estimated=estimated, actual=actual, table=table
    )
