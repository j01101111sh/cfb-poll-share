"""Shared builders for game-points tests: a small season, games and a ranking."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from rankings.models import Mode, RankingConfig, RuleKind
from rankings.tests.factories import PointsRuleFactory, RankingConfigFactory
from stats.models import Classification, Game, Season, StatDefinition, TeamSeason
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

SEASON = 2031
YARDS = "team.total_yards"


def kickoff(week: int) -> datetime:
    """Return the kickoff of ``week``, a week apart."""
    return datetime(2031, 8, 30, 19, 30, tzinfo=UTC) + timedelta(weeks=week - 1)


@dataclass(frozen=True, slots=True)
class World:
    """A season with three FBS teams, an FCS team and a yards stat."""

    season: Season
    teams: dict[str, TeamSeason]


def build_world() -> World:
    """Create the season, its team seasons and the yards stat."""
    season = SeasonFactory.create(year=SEASON)
    teams = {
        name: TeamSeasonFactory.create(
            season=season,
            team=TeamFactory.create(school=name),
            classification=(
                Classification.FCS if name == "Delta" else Classification.FBS
            ),
        )
        for name in ("Alpha", "Bravo", "Charlie", "Delta")
    }
    StatDefinitionFactory.create(key=YARDS, label="Total yards")
    return World(season, teams)


def play(
    world: World,
    home: str,
    away: str,
    score: tuple[int, int],
    week: int = 1,
    yards: tuple[float, float] | None = None,
    **fields: object,
) -> Game:
    """Play a completed game and optionally store both sides' yardage."""
    game = GameFactory.create(
        **{
            "season": world.season,
            "week": week,
            "start_date": kickoff(week),
            "home_team_season": world.teams[home],
            "away_team_season": world.teams[away],
            "home_points": score[0],
            "away_points": score[1],
            "completed": True,
            **fields,
        }
    )
    if yards is not None:
        stat = StatDefinition.objects.get(key=YARDS)
        for name, value in ((home, yards[0]), (away, yards[1])):
            TeamGameStatFactory.create(
                game=game,
                team_season=world.teams[name],
                stat_definition=stat,
                value=value,
            )
    return game


def points_config(world: World, **fields: object) -> RankingConfig:
    """Create a game-points ranking of the season with a 3 points win rule."""
    config = RankingConfigFactory.create(
        mode=Mode.POINTS, season=world.season, **fields
    )
    PointsRuleFactory.create(config=config, kind=RuleKind.WIN, points=Decimal(3))
    config.save()
    return config
