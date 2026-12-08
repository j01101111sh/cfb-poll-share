"""Tests for points per game and scoring margin, derived from game results."""

from datetime import timedelta

import pytest
from django.utils import timezone
from pytest_django.fixtures import DjangoAssertNumQueries

from stats.models import Game, Season, StatDefinition, TeamSeason
from stats.services.derived_team_stats import team_season_values
from stats.services.game_totals import (
    GAMES_KEY,
    POINTS_AGAINST_KEY,
    POINTS_FOR_KEY,
    game_totals,
)
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardQuery,
    run_leaderboard,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import GameFactory, SeasonFactory, TeamSeasonFactory

pytestmark = pytest.mark.django_db

YEAR = 2025


def _played(
    season: Season,
    home: TeamSeason,
    away: TeamSeason,
    home_points: int | None,
    away_points: int | None,
    **fields: object,
) -> Game:
    """Create a completed game in the past with the given score."""
    values: dict[str, object] = {"completed": True, **fields}
    return GameFactory.create(
        season=season,
        home_team_season=home,
        away_team_season=away,
        home_points=home_points,
        away_points=away_points,
        **values,
    )


def _season_of_three() -> tuple[Season, TeamSeason, TeamSeason, TeamSeason]:
    """Build a season where A beats B 31-10, then loses at C 17-24."""
    season = SeasonFactory.create(year=YEAR)
    a, b, c = (TeamSeasonFactory.create(season=season) for _ in range(3))
    _played(season, a, b, 31, 10)
    _played(season, c, a, 24, 17)
    return season, a, b, c


def _rank(key: str) -> dict[int, float | None]:
    """Rank the FBS cohort by ``key`` and return sort values by team season."""
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=key,
            stat_keys=(),
            filters=LeaderboardFilters(),
        )
    )
    return {row.entity_id: row.sort_value for row in page.rows}


def test_totals_match_a_hand_worked_fixture() -> None:
    """A: 48 for, 34 against in 2 games. B: 10/31 in 1. C: 24/17 in 1."""
    _, a, b, c = _season_of_three()
    totals = game_totals(season_id=a.season_id)
    points = {GAMES_KEY: 2, POINTS_FOR_KEY: 48, POINTS_AGAINST_KEY: 34}
    # Record keys are covered in test_records_and_schedule.py.
    assert {k: totals[a.pk][k] for k in points} == points
    assert totals[b.pk][POINTS_FOR_KEY] == 10
    assert totals[b.pk][POINTS_AGAINST_KEY] == 31
    assert totals[c.pk][POINTS_FOR_KEY] == 24
    assert totals[c.pk][POINTS_AGAINST_KEY] == 17
    assert game_totals(team_season_ids=[b.pk]) == {b.pk: totals[b.pk]}


def test_derived_values_in_python() -> None:
    """Points per game, allowed and margin follow from the totals."""
    seed_stat_definitions()
    _, a, _, _ = _season_of_three()
    values = team_season_values(a.pk)
    assert values["team.points_per_game"] == 24
    assert values["team.points_allowed_per_game"] == 17
    assert values["team.scoring_margin"] == 7


def test_ranked_in_sql_with_the_right_direction() -> None:
    """Margin and points rank high-first, points allowed low-first."""
    seed_stat_definitions()
    _, a, b, c = _season_of_three()
    assert _rank("team.points_per_game") == {a.pk: 24, c.pk: 24, b.pk: 10}
    assert _rank("team.scoring_margin") == {a.pk: 7, c.pk: 7, b.pk: -21}
    allowed = _rank("team.points_allowed_per_game")
    assert allowed == {a.pk: 17, c.pk: 17, b.pk: 31}
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key="team.points_allowed_per_game",
            stat_keys=(),
            filters=LeaderboardFilters(),
        )
    )
    assert page.rows[-1].entity_id == b.pk
    assert page.rows[-1].rank == 3


def test_uncounted_games_are_left_out() -> None:
    """Cancelled, unscored, unfinished and future games do not count."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b = (
        TeamSeasonFactory.create(season=season),
        TeamSeasonFactory.create(season=season),
    )
    _played(season, a, b, 20, 10)
    _played(season, a, b, 99, 0, cancelled=True)
    _played(season, a, b, None, None)
    _played(season, a, b, 50, 0, completed=False)
    future = timezone.now() + timedelta(days=3)
    _played(season, a, b, 60, 0, start_date=future)
    assert game_totals(season_id=season.pk)[a.pk][GAMES_KEY] == 1
    assert team_season_values(a.pk)["team.points_per_game"] == 20


def test_team_without_games_has_no_value() -> None:
    """No counted games means no value, never a zero."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    idle = TeamSeasonFactory.create(season=season)
    assert idle.pk not in _rank("team.points_per_game")
    assert "team.points_per_game" not in team_season_values(idle.pk)


def test_ranking_by_points_does_not_add_queries(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """A game-derived stat costs one extra query, for the shown teams' totals."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    teams = [TeamSeasonFactory.create(season=season) for _ in range(6)]
    for index in range(0, 6, 2):
        _played(season, teams[index], teams[index + 1], 30 + index, 7)
    assert StatDefinition.objects.filter(key="team.points_per_game").exists()
    with django_assert_num_queries(4):
        page = run_leaderboard(
            LeaderboardQuery(
                entity="team",
                season=YEAR,
                sort_key="team.points_per_game",
                stat_keys=(),
                filters=LeaderboardFilters(),
            )
        )
    assert len(page.rows) == 6
