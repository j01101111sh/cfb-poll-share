"""Builders shared by the results service and view tests."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from rankings.models import RankingConfig
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Game, StatDefinition, TeamSeason
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

SEASON = 2031


@dataclass(frozen=True, slots=True)
class Fixture:
    """A small ranking: three teams, two stats and the config that ranks them."""

    config: RankingConfig
    teams: dict[str, TeamSeason]
    points: StatDefinition
    allowed: StatDefinition


GAME_LEVEL_KEYS = ("team.total_yards", "team.turnovers_lost")


def build_ranking(
    *,
    keys: tuple[str, str] = ("team.pts_test", "team.allowed_test"),
    **config_fields: object,
) -> Fixture:
    """Create a ranking where Alpha beats Bravo beats Charlie on both stats.

    ``points`` is higher-is-better and ``allowed`` is lower-is-better, both
    weighted 1, so the order is the same under z-scores and percentiles.
    ``keys`` names the two stats; ``GAME_LEVEL_KEYS`` gives stats that exist
    in box scores, which as-of-week rankings need.
    """
    season = SeasonFactory.create(year=SEASON)
    config = RankingConfigFactory.create(season=season, **config_fields)
    points = StatDefinitionFactory.create(key=keys[0], label="Points")
    allowed = StatDefinitionFactory.create(
        key=keys[1], label="Allowed", higher_is_better=False
    )
    RankingComponentFactory.create(config=config, stat=points, weight=Decimal(1))
    RankingComponentFactory.create(config=config, stat=allowed, weight=Decimal(1))
    teams: dict[str, TeamSeason] = {}
    for name, scored, conceded in (
        ("Alpha", 40, 10),
        ("Bravo", 30, 20),
        ("Charlie", 20, 30),
    ):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=name)
        )
        teams[name] = team_season
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=points, value=scored
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=allowed, value=conceded
        )
    return Fixture(config=config, teams=teams, points=points, allowed=allowed)


def add_game(
    fixture: Fixture,
    week: int,
    kickoff: datetime,
    values: dict[str, tuple[float, float]],
) -> Game:
    """Play games in ``week`` and store each team's two box-score values.

    ``values`` maps a team name to ``(points stat, allowed stat)``. Each team
    gets its own game against an unlisted opponent, so teams never share rows.
    """
    last: Game | None = None
    for name, (first, second) in values.items():
        last = game_row = GameFactory.create(
            season_id=SEASON,
            week=week,
            start_date=kickoff,
            home_team_season=fixture.teams[name],
        )
        for stat, value in ((fixture.points, first), (fixture.allowed, second)):
            TeamGameStatFactory.create(
                game=game_row,
                team_season=fixture.teams[name],
                stat_definition=stat,
                value=value,
            )
    assert last is not None
    return last


def week_start(week: int) -> datetime:
    """Return a kickoff for ``week``: one week apart from Aug 30, 2031."""
    return datetime(2031, 8, 30, 19, 30, tzinfo=UTC) + timedelta(weeks=week - 1)
