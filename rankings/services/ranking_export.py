"""A ranking's results as an export (E11-05).

The rows are exactly what the results table shows for the same ``week`` and
``poll`` parameters, as raw numbers: rank, composite score, each component's
contribution (a formula ranking lists the stats it reads instead), and for
every poll shown the team's poll rank and the delta (positive when the ranking rates the team higher than the poll does).
"""

from collections.abc import Iterator

from core.services.export_stream import Cell, ExportTable
from rankings.models import RankingConfig
from rankings.services.ranking_results import ResultRow, build_results


def _poll_cells(row: ResultRow, poll_types: tuple[str, ...]) -> Iterator[Cell]:
    """Yield the poll rank and delta of ``row`` for each poll in order."""
    for poll_type in poll_types:
        delta = row.deltas[poll_type]
        yield delta.poll_rank
        # Only a team that is ranked in a released poll has a delta to report.
        yield delta.amount if delta.kind in {"up", "down", "same"} else None


def ranking_export(
    config: RankingConfig, week: str = "", poll: str = ""
) -> ExportTable:
    """Return the results of ``config`` for the chosen poll week as a table.

    Access is the caller's job; this only reads the cached results.
    """
    results = build_results(config, week, poll)
    keys = tuple(c.key for c in results.components)
    input_keys = tuple(c.key for c in results.inputs)
    poll_types = tuple(p.poll_type for p in results.poll_columns)
    columns = (
        "rank",
        "team",
        "conference",
        "composite",
        "imputed_stats",
        "note",
        *(f"contribution_{key}" for key in keys),
        *(f"input_{key}" for key in input_keys),
        *(f"{p}_{field}" for p in poll_types for field in ("rank", "delta")),
    )
    rows = (
        (
            row.rank,
            row.team,
            row.conference,
            row.composite,
            ";".join(row.imputed),
            row.note,
            *(row.contributions.get(key) for key in keys),
            *(row.inputs.get(key) for key in input_keys),
            *_poll_cells(row, poll_types),
        )
        for row in results.rows
    )
    return ExportTable(
        entity=f"ranking-{config.slug}",
        season=results.season,
        columns=columns,
        rows=rows,
    )
