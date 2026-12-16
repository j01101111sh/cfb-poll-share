"""Tests for the stat explorer page (#601)."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.services.stat_explorer import explore_stat
from stats.models import PollType, Season, StatDefinition, StatEntity
from stats.tests.factories import (
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON = 2031


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start each test with an empty cache (explorer pages are cached)."""
    cache.clear()


def _league(values: list[float], other: list[float] | None = None) -> StatDefinition:
    """Create FBS teams with the stat ``team.explore_a`` (and ``team.explore_b``)."""
    season = Season.objects.filter(year=SEASON).first() or SeasonFactory.create(
        year=SEASON
    )
    first = StatDefinitionFactory.create(key="team.explore_a", label="Explore A")
    second = StatDefinitionFactory.create(key="team.explore_b", label="Explore B")
    for index, value in enumerate(values):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"Team {index}")
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=first, value=value
        )
        if other is not None:
            TeamSeasonStatFactory.create(
                team_season=team_season, stat_definition=second, value=other[index]
            )
    return first


def test_unknown_or_non_team_stats_are_not_explored() -> None:
    """A key that is no active team stat gives None (a 404 on the page)."""
    StatDefinitionFactory.create(key="player.explore", entity=StatEntity.PLAYER)
    assert explore_stat("team.missing", SEASON) is None
    assert explore_stat("player.explore", SEASON) is None


def test_coverage_best_worst_and_spread() -> None:
    """Teams are ranked by the stat's direction and the summary is computed."""
    _league([10, 20, 30, 40, 50, 60])
    page = explore_stat("team.explore_a", SEASON)
    assert page is not None
    assert page.with_value == 6
    assert (page.low, page.high, page.median) == (10, 60, 35)
    assert page.best[0].team == "Team 5"
    assert page.best[0].rank == 1
    assert page.worst[0].team == "Team 0"
    assert page.worst[0].rank == 6
    assert sum(b.count for b in page.bins) == 6
    assert page.coverage == 1.0


def test_lower_is_better_flips_the_order() -> None:
    """A stat where lower is better puts the smallest value first."""
    first = _league([1, 2, 3, 4, 5, 6])
    first.higher_is_better = False
    first.save()
    page = explore_stat("team.explore_a", SEASON)
    assert page is not None
    assert page.best[0].team == "Team 0"


def test_correlated_stats_are_listed() -> None:
    """A stat that rises with this one shows as a positive correlation."""
    _league([1, 2, 3, 4, 5, 6], other=[2, 4, 6, 8, 10, 12])
    page = explore_stat("team.explore_a", SEASON)
    assert page is not None
    assert [c.key for c in page.positive] == ["team.explore_b"]
    assert page.positive[0].r == pytest.approx(1.0)
    assert page.negative == ()


def test_agreement_with_the_polls() -> None:
    """The stat's order is correlated with the latest poll's ranks."""
    _league([10, 20, 30, 40, 50, 60])
    season = Season.objects.get(year=SEASON)
    poll = PollFactory.create(season=season, poll_type=PollType.AP)
    from stats.models import TeamSeason

    teams = {ts.team.school: ts for ts in TeamSeason.objects.filter(season=season)}
    for rank, name in enumerate(
        ["Team 5", "Team 4", "Team 3", "Team 2", "Team 1", "Team 0"], start=1
    ):
        PollEntryFactory.create(poll=poll, team_season=teams[name], rank=rank)
    page = explore_stat("team.explore_a", SEASON)
    assert page is not None
    (row,) = page.polls
    assert row.spearman == pytest.approx(1.0)
    assert page.poll_label == "Week 1"


def test_a_stat_with_no_values_explains_itself() -> None:
    """With no team values the page says so."""
    SeasonFactory.create(year=SEASON)
    StatDefinitionFactory.create(key="team.explore_a")
    page = explore_stat("team.explore_a", SEASON)
    assert page is not None
    assert "No team has a value" in page.problem


def test_a_stat_without_a_game_source_has_no_as_of_view() -> None:
    """Asking for an as-of week of a season-only stat gives a message, not an error."""
    _league([1, 2, 3, 4, 5, 6])
    from datetime import UTC, datetime

    from stats.tests.factories import GameFactory

    GameFactory.create(
        season_id=SEASON, week=2, start_date=datetime(2031, 9, 6, tzinfo=UTC)
    )
    page = explore_stat("team.explore_a", SEASON, week=2)
    assert page is not None
    assert "no game-by-game source" in page.problem


def _client() -> Client:
    """Return a client signed in as a new member."""
    client = Client()
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_the_page_renders_for_members_and_redirects_anonymous() -> None:
    """A signed-in member reads the page; a signed-out visitor signs in first."""
    _league([1, 2, 3, 4, 5, 6], other=[2, 4, 6, 8, 10, 12])
    url = reverse("rankings:stat", args=["team.explore_a"])
    response = _client().get(url, {"season": SEASON})
    body = response.content.decode()
    assert response.status_code == 200
    assert "Explore A" in body
    assert "Best and worst teams" in body
    assert "Explore B" in body
    assert Client().get(url).status_code == 302


def test_an_unknown_stat_is_a_404() -> None:
    """A key that names no stat is not found."""
    response = _client().get(reverse("rankings:stat", args=["team.nope"]))
    assert response.status_code == 404


def test_the_builder_links_to_the_stat_page() -> None:
    """The picker links each stat to its explorer page."""
    _league([1, 2, 3, 4, 5, 6])
    response = _client().get(reverse("rankings:new"))
    assert (
        reverse("rankings:stat", args=["team.explore_a"]) in response.content.decode()
    )
