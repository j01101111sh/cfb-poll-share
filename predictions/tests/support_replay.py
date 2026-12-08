"""A small recorded season for the replay harness tests."""

from datetime import timedelta

from rankings.tests.support_results import SEASON, week_start
from stats.models import Game, StatDefinition, TeamSeason
from stats.tests.factories import (
    BettingLineFactory,
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

# Each week: (home, away, home points, away points); the second game kicks off
# three hours after the first.
WEEKS: dict[int, tuple[tuple[str, str, int, int], ...]] = {
    1: (("Alpha", "Bravo", 35, 14), ("Charlie", "Delta", 21, 24)),
    2: (("Alpha", "Charlie", 28, 21), ("Bravo", "Delta", 17, 20)),
    3: (("Alpha", "Delta", 31, 10), ("Bravo", "Charlie", 24, 27)),
}


def build_season() -> list[Game]:
    """Play three weeks among four teams, with box scores and one line each.

    Yards follow the points, so a team that scores a lot also has a high yards
    score, and turnovers are the same for everyone.
    """
    season = SeasonFactory.create(year=SEASON)
    yards = StatDefinitionFactory.create(key="team.total_yards", label="Total yards")
    turnovers = StatDefinitionFactory.create(
        key="team.turnovers_lost", label="Turnovers", higher_is_better=False
    )
    teams: dict[str, TeamSeason] = {
        name: TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=name)
        )
        for name in ("Alpha", "Bravo", "Charlie", "Delta")
    }
    games: list[Game] = []
    for week, rows in WEEKS.items():
        for slot, (home, away, home_pts, away_pts) in enumerate(rows):
            game = GameFactory.create(
                season=season,
                week=week,
                start_date=week_start(week) + timedelta(hours=3 * slot),
                home_team_season=teams[home],
                away_team_season=teams[away],
                completed=True,
                home_points=home_pts,
                away_points=away_pts,
            )
            for team_name, points in ((home, home_pts), (away, away_pts)):
                _box_score(game, teams[team_name], yards, turnovers, points)
            BettingLineFactory.create(game=game)
            games.append(game)
    return games


def _box_score(
    game: Game,
    team: TeamSeason,
    yards: StatDefinition,
    turnovers: StatDefinition,
    points: int,
) -> None:
    """Store a team's yards and turnovers for ``game``."""
    TeamGameStatFactory.create(
        game=game, team_season=team, stat_definition=yards, value=points * 12
    )
    TeamGameStatFactory.create(
        game=game, team_season=team, stat_definition=turnovers, value=1
    )
