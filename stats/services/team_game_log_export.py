"""A team season's game log as an export (E11-05).

One row per counted game from the team's side, oldest first, with the stored
box-score stats the team has for that season. Reads the same service as the
team page, so the rows agree with the page's game log.
"""

import logging
from collections.abc import Mapping

from django.http import Http404

from core.services.export_stream import Cell, ExportTable
from stats.models import StatDefinition, StatEntity, Team, TeamGameStat, TeamSeason
from stats.services.profile_games import GameLine, load_team_log

logger = logging.getLogger(__name__)

BASE_COLUMNS = (
    "season",
    "season_type",
    "week",
    "kickoff_utc",
    "opponent",
    "venue",
    "conference_game",
    "result",
    "points_for",
    "points_against",
)


def _season(team: Team, raw: str | None) -> TeamSeason | None:
    """Return the requested season of ``team``, else their latest, else None."""
    seasons = {ts.season_id: ts for ts in TeamSeason.objects.filter(team=team)}
    try:
        year = int(raw) if raw is not None and raw != "" else None
    except ValueError:
        year = None
    if year in seasons:
        return seasons[year]
    return seasons[max(seasons)] if seasons else None


def _stat_keys(team_season: TeamSeason) -> tuple[str, ...]:
    """Return the keys of the stored game stats this team season has, sorted."""
    keys = (
        TeamGameStat.objects.filter(team_season=team_season)
        .order_by("stat_definition__key")
        .values_list("stat_definition__key", flat=True)
        .distinct()
    )
    return tuple(str(key) for key in keys)


def _row(season: int, line: GameLine, keys: tuple[str, ...]) -> tuple[Cell, ...]:
    """Return one game as cells matching the columns."""
    return (
        season,
        line.season_type,
        line.week,
        line.start_date.isoformat() if line.start_date else None,
        line.opponent,
        line.venue.value,
        line.conference_game,
        line.result.value,
        line.points_for,
        line.points_against,
        *(line.values.get(key) for key in keys),
    )


def team_game_log_export(pk: int, params: Mapping[str, str]) -> ExportTable:
    """Return the game log of team ``pk``; ``season`` picks the year.

    Raises ``Http404`` when there is no such team.
    """
    team = Team.objects.filter(pk=pk).first()
    if team is None:
        raise Http404("No such team")
    entity = f"team-{team.pk}-game-log"
    team_season = _season(team, params.get("season"))
    if team_season is None:
        return ExportTable(entity=entity, season=None, columns=BASE_COLUMNS, rows=())
    keys = _stat_keys(team_season)
    # Keys come from stored rows, so every one has a definition for this entity.
    known = set(
        StatDefinition.objects.filter(key__in=keys, entity=StatEntity.TEAM).values_list(
            "key", flat=True
        )
    )
    keys = tuple(k for k in keys if k in known)
    log = load_team_log(team_season.pk, keys)
    logger.debug("Team game log export %d: %d games", team.pk, len(log.lines))
    return ExportTable(
        entity=entity,
        season=team_season.season_id,
        columns=(*BASE_COLUMNS, *keys),
        rows=(_row(team_season.season_id, line, keys) for line in log.lines),
    )
