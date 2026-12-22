"""The per-game table of a simulation report (#521)."""

from core.services.tables import Column, Table, build_table
from predictions.services.simulation_grading import SimulationReport, SimulationRow
from stats.services.game_links import game_link

# En dash for a missing value.
DASH = "\u2013"

_COLUMNS = (
    Column(label="Week", frozen=True),
    Column(label="Matchup", frozen=True),
    Column(label="Estimate"),
    Column(label="Win probability", numeric=True),
    Column(label="Final"),
    Column(label="Result"),
    Column(label="Spread error", numeric=True, secondary=True),
    Column(label="Vegas line", secondary=True),
    Column(label="Poll pick", secondary=True),
)


def _side(row: SimulationRow, home: bool | None) -> str:
    """Name the favored team for ``home`` (True home, False away, None none)."""
    if home is None:
        return DASH
    return row.game.home if home else row.game.away


def _estimate(row: SimulationRow) -> str:
    """Describe the model's call as ``Team by 3.5`` or a dash if unrated."""
    estimate = row.game.estimate
    if estimate is None:
        return "Not rated"
    team = row.game.home if estimate.margin >= 0 else row.game.away
    return f"{team} by {abs(estimate.margin):.1f}"


def _result(row: SimulationRow) -> str:
    """Return Win, Loss or why the game has no result."""
    if row.final_margin is None:
        return "Not final"
    if row.game.estimate is None:
        return "Not rated"
    if row.final_margin == 0:
        return "Tie"
    return "Win" if row.correct is True else "Loss"


def build_simulation_table(report: SimulationReport) -> Table:
    """Return one row per simulated game."""
    rows = []
    for row in report.rows:
        estimate = row.game.estimate
        spread = row.vegas_spread
        rows.append(
            (
                row.game.week,
                game_link(row.game.game_id, f"{row.game.away} at {row.game.home}"),
                _estimate(row),
                f"{estimate.home_win_probability * 100:.0f}% {row.game.home}"
                if estimate
                else DASH,
                f"{row.final_away}{DASH}{row.final_home}"
                if row.final_home is not None
                else DASH,
                _result(row),
                f"{row.spread_error:+.1f}" if row.spread_error is not None else DASH,
                f"{row.game.home} {spread:+.1f}" if spread is not None else DASH,
                _side(row, row.poll_pick_home),
            )
        )
    return build_table(
        caption="Simulated games, in kickoff order",
        columns=_COLUMNS,
        rows=rows,
        empty_title="No games to simulate",
        empty_message="There are no regular-season games from that week on.",
        table_id="simulation-table",
    )
