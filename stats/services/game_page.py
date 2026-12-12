"""Build the game page: two teams, kickoff, result and status."""

import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from django.http import Http404
from django.urls import reverse

from stats.models import Game, SeasonType, TeamSeason
from stats.services.team_logos import logo_file

logger = logging.getLogger(__name__)


class GameStatus(StrEnum):
    """Where a game stands, for the status line."""

    CANCELLED = "Cancelled"
    FINAL = "Final"
    SCHEDULED = "Scheduled"
    NOT_IN_FEED = "Not in the latest schedule"


@dataclass(frozen=True, slots=True, kw_only=True)
class GameSide:
    """One team's side of a game."""

    school: str
    team_href: str
    logo_url: str | None
    conference: str | None
    points: int | None
    is_winner: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class GamePage:
    """Everything the game page shows."""

    game: Game
    away: GameSide
    home: GameSide
    status: GameStatus
    kickoff: datetime | None
    kickoff_time_tbd: bool
    week_label: str
    venue_notes: tuple[str, ...]


def _side(team_season: TeamSeason, points: int | None, other: int | None) -> GameSide:
    """Return one side, marking it the winner when both scores are in and it leads."""
    team = team_season.team
    return GameSide(
        school=team.school,
        team_href=reverse("stats:team-profile", kwargs={"pk": team.pk}),
        logo_url=(
            reverse("stats:team-logo", kwargs={"cfbd_id": team.cfbd_id})
            if logo_file(team) is not None
            else None
        ),
        conference=team_season.conference.name if team_season.conference else None,
        points=points,
        is_winner=points is not None and other is not None and points > other,
    )


def _status(game: Game) -> GameStatus:
    """Return the status, with cancellation taking priority over everything."""
    if game.cancelled:
        return GameStatus.CANCELLED
    if game.completed:
        return GameStatus.FINAL
    if game.missing_from_feed:
        return GameStatus.NOT_IN_FEED
    return GameStatus.SCHEDULED


def build_game_page(pk: int) -> GamePage:
    """Return the page for ``Game`` ``pk``.

    Raises:
        Http404: If no such game is stored.
    """
    game = (
        Game.objects.select_related(
            "season",
            "home_team_season__team",
            "home_team_season__conference",
            "away_team_season__team",
            "away_team_season__conference",
        )
        .filter(pk=pk)
        .first()
    )
    if game is None:
        logger.debug("Game page requested for unknown game %s", pk)
        raise Http404("No such game.")
    notes = tuple(
        note
        for flag, note in (
            (game.neutral_site, "Neutral site"),
            (game.conference_game, "Conference game"),
        )
        if flag
    )
    part = (
        "Postseason"
        if game.season_type == SeasonType.POSTSEASON
        else f"Week {game.week}"
    )
    return GamePage(
        game=game,
        away=_side(game.away_team_season, game.away_points, game.home_points),
        home=_side(game.home_team_season, game.home_points, game.away_points),
        status=_status(game),
        kickoff=game.start_date,
        kickoff_time_tbd=game.start_time_tbd,
        week_label=f"{game.season.year} · {part}",
        venue_notes=notes,
    )
