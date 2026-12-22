"""The graded game log: every pick, its lock-time context and how it ended.

Reads ``GradeResult`` only. Everything shown about the line and the polls was
copied onto the pick when it locked, so the log cannot show information from
after kickoff as if it had been known before.
"""

import logging
from dataclasses import dataclass
from typing import Literal

from django.core.paginator import Page, Paginator
from django.db.models import QuerySet
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.services.tables import Column, Table, build_table
from predictions.models import GradeResult, PredictiveModel
from stats.models import Game
from stats.services.game_links import game_link

logger = logging.getLogger(__name__)

PAGE_SIZE = 25

Outcome = Literal["", "correct", "incorrect"]
OUTCOME_CHOICES = (
    ("", "All results"),
    ("correct", "Correct"),
    ("incorrect", "Incorrect"),
)

GRADED_COLUMNS = (
    Column(label="Week", frozen=True),
    Column(label="Matchup", frozen=True),
    Column(label="Pick"),
    Column(label="Predicted margin", numeric=True),
    Column(label="Lock-time line"),
    Column(label="Final"),
    Column(label="Flags"),
)
EXCLUDED_COLUMNS = (
    Column(label="Week", frozen=True),
    Column(label="Matchup", frozen=True),
    Column(label="Why it is not graded"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class GameLogFilters:
    """Validated filters. ``week`` is ``(season, season_type, week)`` or None."""

    week: tuple[int, str, int] | None = None
    outcome: Outcome = ""
    close_only: bool = False
    disagree_only: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class GameLog:
    """Both sections of the log, each already paginated."""

    graded: Page
    graded_table: Table
    excluded: Page
    excluded_table: Table


def week_value(season: int, season_type: str, week: int) -> str:
    """Return the form value for a week."""
    return f"{season}-{season_type}-{week}"


def parse_week(value: str) -> tuple[int, str, int] | None:
    """Return ``(season, season_type, week)`` from a form value, or None."""
    parts = value.split("-")
    if len(parts) != 3 or not (parts[0].isdigit() and parts[2].isdigit()):
        return None
    return int(parts[0]), parts[1], int(parts[2])


def week_choices(model: PredictiveModel) -> list[tuple[str, str]]:
    """Return the weeks this model has results for, newest first."""
    rows = (
        GradeResult.objects.filter(model=model)
        .values_list("game__season_id", "game__season_type", "game__week")
        .distinct()
        .order_by("-game__season_id", "game__season_type", "-game__week")
    )
    return [
        (
            week_value(season, kind, week),
            f"{season} week {week}" + (f" ({kind})" if kind != "regular" else ""),
        )
        for season, kind, week in rows
    ]


def _results(model: PredictiveModel, filters: GameLogFilters) -> QuerySet[GradeResult]:
    """Return the model's results narrowed by the week filter only."""
    queryset = GradeResult.objects.filter(model=model).select_related(
        "pick",
        "game__home_team_season__team",
        "game__away_team_season__team",
    )
    if filters.week is not None:
        season, kind, week = filters.week
        queryset = queryset.filter(
            game__season_id=season, game__season_type=kind, game__week=week
        )
    return queryset.order_by("game__start_date", "game_id")


def _graded(
    queryset: QuerySet[GradeResult], filters: GameLogFilters
) -> QuerySet[GradeResult]:
    """Return graded rows that pass the close, disagreement and result filters."""
    queryset = queryset.filter(exclusion_reason="")
    if filters.close_only:
        queryset = queryset.filter(close_game=True)
    if filters.disagree_only:
        queryset = queryset.filter(agreed_with_vegas=False)
    if filters.outcome == "correct":
        queryset = queryset.filter(su_correct=True)
    elif filters.outcome == "incorrect":
        queryset = queryset.filter(su_correct=False)
    return queryset


def _team(game: Game, home: bool) -> str:
    """Return the school name of a game's home or away team."""
    side = game.home_team_season if home else game.away_team_season
    return side.team.school


def _matchup(game: Game) -> str:
    """Return ``Away at Home``, or ``Away vs Home`` at a neutral site."""
    joiner = "vs" if game.neutral_site else "at"
    return f"{_team(game, False)} {joiner} {_team(game, True)}"


def _week(game: Game) -> str:
    """Return a short week label such as ``2025 W3``."""
    suffix = "" if game.season_type == "regular" else f" {game.season_type}"
    return f"{game.season_id} W{game.week}{suffix}"


def _line(result: GradeResult) -> str:
    """Return the line the pick saw: the favorite and the points, or a dash."""
    pick = result.pick
    if pick is None or pick.line_spread is None:
        return "No line"
    spread = abs(pick.line_spread)
    if spread == 0:
        return "Pick'em"
    home = pick.line_spread < 0
    return f"{_team(result.game, home)} -{spread.normalize():f}"


def _flags(result: GradeResult) -> SafeString:
    """Return the SU, close-game and Vegas-disagreement badges as text pills."""
    items: list[tuple[str, str]] = [
        ("SU correct", "text-success")
        if result.su_correct is True
        else ("SU wrong", "text-danger")
    ]
    if result.close_game is True:
        items.append(("Close game", "text-warning"))
    if result.agreed_with_vegas is False:
        items.append(("Vegas disagreement", "text-warning"))
    return format_html(
        '<span class="flex flex-wrap gap-1">{}</span>',
        format_html_join(
            "",
            '<span class="rounded border border-line px-2 py-0.5 text-xs '
            'font-semibold {}">{}</span>',
            ((colour, label) for label, colour in items),
        ),
    )


def _picked(result: GradeResult) -> str:
    """Return the school the model picked."""
    pick = result.pick
    if pick is None or pick.pick_home is None:
        return "—"
    school = _team(result.game, pick.pick_home)
    return f"{school} (toss-up)" if pick.toss_up else school


def _final(result: GradeResult) -> str:
    """Return the final score with team names."""
    return (
        f"{_team(result.game, True)} {result.home_points}, "
        f"{_team(result.game, False)} {result.away_points}"
    )


def _graded_row(result: GradeResult) -> tuple[object, ...]:
    """Return one graded table row."""
    margin = result.pick.margin if result.pick else None
    return (
        _week(result.game),
        game_link(result.game_id, _matchup(result.game)),
        _picked(result),
        "—" if margin is None else f"{margin:+.1f}",
        _line(result),
        _final(result),
        _flags(result),
    )


def _excluded_row(result: GradeResult) -> tuple[object, ...]:
    """Return one excluded table row, with the reason in words."""
    return (
        _week(result.game),
        game_link(result.game_id, _matchup(result.game)),
        result.get_exclusion_reason_display(),
    )


def build_game_log(
    model: PredictiveModel,
    filters: GameLogFilters,
    *,
    page: str | None,
    excluded_page: str | None,
) -> GameLog:
    """Build both sections for ``model``.

    The close, disagreement and result filters narrow only the graded table:
    an excluded game has none of those facts, so it stays listed under the
    week filter alone.
    """
    base = _results(model, filters)
    graded = Paginator(_graded(base, filters), PAGE_SIZE).get_page(page)
    excluded = Paginator(base.exclude(exclusion_reason=""), PAGE_SIZE).get_page(
        excluded_page
    )
    return GameLog(
        graded=graded,
        graded_table=build_table(
            caption=f"Graded picks for {model.name}",
            columns=GRADED_COLUMNS,
            rows=[_graded_row(r) for r in graded.object_list],
            empty_title="No graded games",
            empty_message="Games appear here once they are final and graded, or no game matches the filters.",
            table_id="graded-games",
        ),
        excluded=excluded,
        excluded_table=build_table(
            caption=f"Games not graded for {model.name}",
            columns=EXCLUDED_COLUMNS,
            rows=[_excluded_row(r) for r in excluded.object_list],
            empty_title="No excluded games",
            empty_message="Every game this model tracked was graded.",
            table_id="excluded-games",
        ),
    )
