"""A model's graded game log as an export (E11-05).

One row per game the model tracked: graded picks first, then the games that
were not graded with the reason in the ``status`` column. The filters are the
page's, and apply the same way (only the week filter narrows the not-graded
rows). Rows stream from ``queryset.iterator``.
"""

import logging
from collections.abc import Iterator
from itertools import chain

from django.http import QueryDict

from core.services.export_stream import CHUNK_SIZE, Cell, ExportTable
from predictions.forms.game_log import GameLogFilterForm
from predictions.models import GradeResult, PredictiveModel
from predictions.services.game_log import (
    GameLogFilters,
    _graded,
    _results,
    parse_week,
    week_choices,
)

logger = logging.getLogger(__name__)

COLUMNS = (
    "season",
    "season_type",
    "week",
    "kickoff_utc",
    "home_team",
    "away_team",
    "neutral_site",
    "status",
    "pick",
    "toss_up",
    "predicted_margin",
    "lock_line_spread",
    "lock_line_favorite",
    "home_points",
    "away_points",
    "su_correct",
    "close_game",
    "agreed_with_vegas",
)


def filters_from_query(model: PredictiveModel, params: QueryDict) -> GameLogFilters:
    """Read the page's filters from ``params``, ignoring any stale value."""
    form = GameLogFilterForm(params or None, week_choices=week_choices(model))
    data = form.cleaned_data if form.is_valid() else {}
    return GameLogFilters(
        week=parse_week(str(data.get("week", ""))),
        outcome=data.get("outcome", ""),
        close_only=bool(data.get("close_only")),
        disagree_only=bool(data.get("disagree_only")),
    )


def _row(result: GradeResult) -> tuple[Cell, ...]:
    """Return one result as cells matching ``COLUMNS``."""
    game = result.game
    pick = result.pick
    picked: str | None = None
    if pick is not None and pick.pick_home is not None:
        side = game.home_team_season if pick.pick_home else game.away_team_season
        picked = side.team.school
    return (
        game.season_id,
        game.season_type,
        game.week,
        game.start_date.isoformat() if game.start_date else None,
        game.home_team_season.team.school,
        game.away_team_season.team.school,
        game.neutral_site,
        result.exclusion_reason or "graded",
        picked,
        pick.toss_up if pick else None,
        pick.margin if pick else None,
        pick.line_spread if pick else None,
        pick.line_favorite if pick else None,
        result.home_points,
        result.away_points,
        result.su_correct,
        result.close_game,
        result.agreed_with_vegas,
    )


def _stream(
    model: PredictiveModel, filters: GameLogFilters
) -> Iterator[tuple[Cell, ...]]:
    """Yield graded rows, then not-graded rows, reading the database in chunks."""
    base = _results(model, filters)
    graded = _graded(base, filters)
    excluded = base.exclude(exclusion_reason="")
    for result in chain(
        graded.iterator(chunk_size=CHUNK_SIZE),
        excluded.iterator(chunk_size=CHUNK_SIZE),
    ):
        yield _row(result)


def game_log_export(model: PredictiveModel, params: QueryDict) -> ExportTable:
    """Return ``model``'s game log, filtered by the page's query parameters."""
    filters = filters_from_query(model, params)
    return ExportTable(
        entity=f"model-{model.slug}-game-log",
        season=filters.week[0] if filters.week else None,
        columns=COLUMNS,
        rows=_stream(model, filters),
    )
