"""Tests for wins, losses, win percentage and strength of schedule."""

import pytest
from pytest_django.fixtures import DjangoAssertNumQueries

from rankings.services.as_of import split_availability
from stats.models import Season, TeamSeason
from stats.services.derived_team_stats import team_season_values
from stats.services.game_totals import (
    OPP_WIN_PCT_KEY,
    WIN_CREDIT_KEY,
    WINS_KEY,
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
    season: Season, home: TeamSeason, away: TeamSeason, hp: int, ap: int, **kw: object
) -> None:
    """Create a completed game in the past with the given score."""
    values: dict[str, object] = {"completed": True, **kw}
    GameFactory.create(
        season=season,
        home_team_season=home,
        away_team_season=away,
        home_points=hp,
        away_points=ap,
        **values,
    )


def _league() -> tuple[TeamSeason, TeamSeason, TeamSeason, TeamSeason, TeamSeason]:
    """Build the hand-worked league.

    A beats B 31-10, C beats A 24-17, B beats D 20-3, C ties D 14-14, and A
    beats F 40-7. Records: A 2-1, B 1-1, C 1-0-1, D 0-1-1, F 0-1.
    """
    season = SeasonFactory.create(year=YEAR)
    a, b, c, d, f = (TeamSeasonFactory.create(season=season) for _ in range(5))
    _played(season, a, b, 31, 10)
    _played(season, c, a, 24, 17)
    _played(season, b, d, 20, 3)
    _played(season, c, d, 14, 14)
    _played(season, a, f, 40, 7)
    return a, b, c, d, f


def _rank(key: str) -> dict[int, float]:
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


def test_wins_losses_and_percentage_count_ties_as_half() -> None:
    """A tie is neither a win nor a loss and is worth half a win."""
    seed_stat_definitions()
    a, _, c, d, _ = _league()
    totals = game_totals(season_id=a.season_id)
    assert (totals[a.pk][WINS_KEY], totals[a.pk][WIN_CREDIT_KEY]) == (2, 2)
    assert totals[c.pk][WIN_CREDIT_KEY] == 1.5
    values = team_season_values(c.pk)
    assert (values["team.wins"], values["team.losses"]) == (1, 0)
    assert values["team.win_pct"] == 0.75
    assert team_season_values(d.pk)["team.win_pct"] == 0.25


def test_strength_of_schedule_matches_hand_computation() -> None:
    """Each opponent is taken without its game against the team."""
    seed_stat_definitions()
    a, b, c, d, f = _league()
    expected = {a.pk: 0.75, b.pk: 0.5, c.pk: 0.5, d.pk: 0.5, f.pk: 0.5}
    totals = game_totals(season_id=a.season_id, include_opponents=True)
    assert {ts: v[OPP_WIN_PCT_KEY] for ts, v in totals.items()} == expected
    subset = game_totals(team_season_ids=[a.pk], include_opponents=True)
    assert subset[a.pk][OPP_WIN_PCT_KEY] == 0.75
    assert team_season_values(a.pk)["team.strength_of_schedule"] == 0.75


def test_sql_ranking_agrees_with_python() -> None:
    """Leaderboards rank the same values the Python path computes."""
    seed_stat_definitions()
    a, b, c, d, f = _league()
    assert _rank("team.wins") == {a.pk: 2, b.pk: 1, c.pk: 1, d.pk: 0, f.pk: 0}
    assert _rank("team.win_pct") == {
        a.pk: 2 / 3,
        b.pk: 0.5,
        c.pk: 0.75,
        d.pk: 0.25,
        f.pk: 0,
    }
    sos = _rank("team.strength_of_schedule")
    assert sos == {a.pk: 0.75, b.pk: 0.5, c.pk: 0.5, d.pk: 0.5, f.pk: 0.5}
    # Fewer losses rank first.
    losses = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key="team.losses",
            stat_keys=(),
            filters=LeaderboardFilters(),
        )
    )
    assert [row.sort_value for row in losses.rows] == sorted(
        row.sort_value for row in losses.rows
    )
    assert losses.rows[0].sort_value == 0


def test_opponent_with_no_other_game_adds_nothing() -> None:
    """F's only game was against A, so it is left out of A's average."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, f = (
        TeamSeasonFactory.create(season=season),
        TeamSeasonFactory.create(season=season),
    )
    _played(season, a, f, 10, 0)
    assert (
        OPP_WIN_PCT_KEY
        not in game_totals(season_id=season.pk, include_opponents=True)[a.pk]
    )
    assert "team.strength_of_schedule" not in team_season_values(a.pk)
    assert team_season_values(a.pk)["team.win_pct"] == 1


def test_cancelled_and_future_games_are_ignored() -> None:
    """Only counted games reach records and schedule strength."""
    seed_stat_definitions()
    a, b, _, _, _ = _league()
    _played(a.season, a, b, 0, 99, cancelled=True)
    _played(a.season, a, b, 0, 99, completed=False)
    assert team_season_values(a.pk)["team.wins"] == 2
    assert team_season_values(a.pk)["team.losses"] == 1


def test_no_games_no_values() -> None:
    """A team with no counted games has no record, never a zero."""
    seed_stat_definitions()
    idle = TeamSeasonFactory.create(season=SeasonFactory.create(year=YEAR))
    values = team_season_values(idle.pk)
    assert "team.wins" not in values
    assert "team.win_pct" not in values


def test_as_of_rankings_do_not_use_them() -> None:
    """As-of rankings call game-result stats unavailable, so nothing leaks."""
    available, unavailable = split_availability(
        ["team.wins", "team.win_pct", "team.strength_of_schedule"]
    )
    assert not available
    assert len(unavailable) == 3


def test_leaderboard_query_count(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """Schedule strength adds one query, for the opponents' other games."""
    seed_stat_definitions()
    _league()
    with django_assert_num_queries(5):
        run_leaderboard(
            LeaderboardQuery(
                entity="team",
                season=YEAR,
                sort_key="team.strength_of_schedule",
                stat_keys=(),
                filters=LeaderboardFilters(),
            )
        )
