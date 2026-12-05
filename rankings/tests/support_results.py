"""Builders shared by the results service and view tests."""

from dataclasses import dataclass
from decimal import Decimal

from rankings.models import RankingConfig
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import StatDefinition, TeamSeason
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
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


def build_ranking(**config_fields: object) -> Fixture:
    """Create a ranking where Alpha beats Bravo beats Charlie on both stats.

    ``points`` is higher-is-better and ``allowed`` is lower-is-better, both
    weighted 1, so the order is the same under z-scores and percentiles.
    """
    season = SeasonFactory.create(year=SEASON)
    config = RankingConfigFactory.create(season=season, **config_fields)
    points = StatDefinitionFactory.create(key="team.pts_test", label="Points")
    allowed = StatDefinitionFactory.create(
        key="team.allowed_test", label="Allowed", higher_is_better=False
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
