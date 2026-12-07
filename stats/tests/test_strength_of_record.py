"""Tests for strength of record (ADR 0008), with hand-worked probabilities."""

import pytest

from rankings.services.as_of import split_availability
from rankings.services.compute import build_matrix
from rankings.tests.factories import RankingConfigFactory
from stats.models import Season, StatDefinition, TeamSeason
from stats.services.derived_team_stats import team_season_values
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardQuery,
    run_leaderboard,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.strength_of_record import (
    RATING_KEY,
    SOR_KEY,
    at_least,
    reference_rating,
    strength_of_record,
    win_probability,
)
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025


def _team(season: Season, rating: float | None) -> TeamSeason:
    """Create a team season, with an SP+ rating when ``rating`` is given."""
    team = TeamSeasonFactory.create(season=season)
    if rating is not None:
        definition = StatDefinition.objects.get(key=RATING_KEY)
        TeamSeasonStatFactory.create(
            team_season=team, stat_definition=definition, value=rating
        )
    return team


def _game(
    season: Season,
    home: TeamSeason,
    away: TeamSeason,
    points: tuple[int, int],
    *,
    neutral: bool = True,
) -> None:
    """Create a completed game in the past."""
    GameFactory.create(
        season=season,
        home_team_season=home,
        away_team_season=away,
        home_points=points[0],
        away_points=points[1],
        completed=True,
        neutral_site=neutral,
    )


def test_poisson_binomial_tail() -> None:
    """Three fair games: P(at least 2 wins) is 1/2, at least 0 is certain."""
    assert at_least([0.5, 0.5, 0.5], 2) == pytest.approx(0.5)
    assert at_least([0.5, 0.5, 0.5], 3) == pytest.approx(0.125)
    assert at_least([0.3], 0) == 1.0
    assert at_least([], 1) == 0.0


def test_reference_is_the_mean_of_the_top_25() -> None:
    """Only the 25 best ratings set the reference team."""
    ratings = {i: float(i) for i in range(30)}
    assert reference_rating(ratings) == pytest.approx(sum(range(5, 30)) / 25)
    assert reference_rating({}) is None


def test_hand_worked_neutral_site_values() -> None:
    """With four teams the reference rating is their mean, 0."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b, c, d = (_team(season, r) for r in (10, -10, 0, 0))
    _game(season, a, c, (30, 10))  # A beats C
    _game(season, a, d, (30, 10))  # A beats D
    _game(season, c, b, (20, 10))  # C beats B
    sor = strength_of_record(season.pk)
    # A: two wins over teams level with the reference, 0.5 * 0.5.
    assert sor[a.pk] == pytest.approx(0.25)
    # C: lost to A (p = Phi(-10/17)), beat B (p = Phi(10/17)); one win needed...
    p = win_probability(10)
    # ...it won only the game against B: P(at least one win in two games).
    assert sor[c.pk] == pytest.approx(1 - (1 - p) * p)
    # B lost its only game, so any team would match 0 wins: certain.
    assert sor[b.pk] == pytest.approx(1.0)
    # D lost its only game to A.
    assert sor[d.pk] == pytest.approx(1.0)


def test_home_field_moves_the_reference_team() -> None:
    """A home team faces a reference team that gives up 2.5 points."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    low, high = _team(season, 0), _team(season, 10)  # reference rating is 5
    _game(season, low, high, (24, 17), neutral=False)
    sor = strength_of_record(season.pk)
    # Reference at the high team's rating gap -5, visiting: -5 - 2.5.
    assert sor[low.pk] == pytest.approx(win_probability(-7.5))
    assert sor[high.pk] == pytest.approx(1.0)


def test_unrated_opponents_are_rated_below_the_worst_team() -> None:
    """A lower-division opponent counts as 7 points below the lowest rating."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b = _team(season, 10), _team(season, -10)  # reference rating is 0
    fcs = _team(season, None)
    _game(season, a, fcs, (40, 0))
    sor = strength_of_record(season.pk)
    # The opponent is rated -17, so a win has probability Phi(17/17).
    assert sor[a.pk] == pytest.approx(win_probability(17))
    assert fcs.pk not in sor
    assert b.pk not in sor  # no games


def test_no_ratings_no_values() -> None:
    """A season without SP+ ratings has no strength of record."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b = _team(season, None), _team(season, None)
    _game(season, a, b, (10, 3))
    assert strength_of_record(season.pk) == {}
    assert SOR_KEY not in team_season_values(a.pk)


def test_ranked_ascending_on_the_leaderboard_and_in_rankings() -> None:
    """Lower is better in leaderboards, and the value reaches ranking inputs."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b, c, d = (_team(season, r) for r in (10, -10, 0, 0))
    _game(season, a, c, (30, 10))
    _game(season, a, d, (30, 10))
    _game(season, c, b, (20, 10))
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=SOR_KEY,
            stat_keys=(),
            filters=LeaderboardFilters(),
        )
    )
    # Ascending: the 2-0 team with the hardest wins is first.
    assert page.rows[0].entity_id == a.pk
    assert page.rows[0].values[SOR_KEY] == pytest.approx(0.25)
    assert [r.sort_value for r in page.rows] == sorted(r.sort_value for r in page.rows)
    assert team_season_values(a.pk)[SOR_KEY] == pytest.approx(0.25)


def test_ranking_matrix_includes_it() -> None:
    """A ranking component on SOR reads the same values."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, c = _team(season, 10), _team(season, 0)
    _game(season, a, c, (30, 10))
    config = RankingConfigFactory.create(season=season)
    matrix = build_matrix(config, YEAR, [SOR_KEY])
    # Reference rating 5; a win over the 0-rated team has probability Phi(5/17).
    assert matrix[a.team_id][SOR_KEY] == pytest.approx(win_probability(5))
    assert matrix[c.team_id][SOR_KEY] == pytest.approx(1.0)


def test_as_of_rankings_treat_it_as_unavailable() -> None:
    """Ratings are snapshots, so as-of rankings and models cannot use them."""
    StatDefinitionFactory.create(key=SOR_KEY)
    available, unavailable = split_availability([SOR_KEY, RATING_KEY])
    assert not available
    assert set(unavailable) == {SOR_KEY, RATING_KEY}
