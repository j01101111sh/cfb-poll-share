"""Tests for the team leaderboard page: access, markup and htmx partials."""

import pytest
from django.test import Client
from django.urls import reverse
from pytest_django.fixtures import DjangoAssertNumQueries

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.models import Season, StatDefinition
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "/leaderboards/"
PARTIAL = {"HX-Request-Type": "partial"}


def _data() -> None:
    """Create two ranked teams on the efficiency tab."""
    stat = StatDefinitionFactory.create(
        key="team.off_ppa", source_field="ppa", short_label="Off PPA", decimals=2
    )
    season = SeasonFactory.create(year=2025)
    for school, value in [("Alpha", 0.3), ("Bravo", 0.1)]:
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=value)


@pytest.mark.parametrize("who", ["anonymous", "user", "staff"])
def test_everyone_can_view(client: Client, who: str) -> None:
    """The leaderboard is public data; there is no owner or other-user case."""
    if who != "anonymous":
        user = UserFactory.create(staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    _data()
    assert client.get(URL, {"category": "efficiency"}).status_code == 200


def test_url_name_makes_the_nav_link_appear(client: Client) -> None:
    """``stats:leaderboards`` is the name the primary navigation looks for."""
    assert reverse("stats:leaderboards") == URL
    assert URL in client.get(URL).content.decode()


def test_full_page_has_tabs_headers_and_aria_sort(client: Client) -> None:
    """A plain request renders the whole page with every control as HTML."""
    _data()
    html = squash(client.get(URL, {"category": "efficiency"}).content.decode())
    assert "<html" in html
    assert 'aria-current="page"' in html
    assert 'aria-sort="descending"' in html
    assert "Alpha" in html
    assert "Bravo" in html
    assert 'id="leaderboard"' in html
    assert 'hx-push-url:inherited="true"' in html


def test_conferences_tab_is_not_boosted(client: Client) -> None:
    """The Conferences tab navigates normally instead of swapping a full page (#811)."""
    _data()
    html = squash(client.get(URL).content.decode())
    assert '<a href="/conferences/" hx-boost="false"' in html


def test_htmx_request_gets_only_the_region_and_vary(client: Client) -> None:
    """A partial request skips the page shell and varies the cache on the header."""
    _data()
    response = client.get(URL, {"category": "efficiency"}, headers=PARTIAL)
    html = squash(response.content.decode())
    assert "<html" not in html
    assert 'id="leaderboard"' in html
    assert "Alpha" in html
    assert "HX-Request-Type" in response.headers["Vary"]


def test_history_restore_gets_the_full_page(client: Client) -> None:
    """Htmx asks for ``full`` on Back, and that must be a whole page."""
    _data()
    response = client.get(URL, headers={"HX-Request-Type": "full"})
    assert "<html" in response.content.decode()


def test_empty_state_without_data(client: Client) -> None:
    """No stats yet: a designed empty state, not an error or blank table."""
    html = squash(client.get(URL).content.decode())
    assert "No team stats yet" in html


def test_empty_filter_result_has_its_own_message(client: Client) -> None:
    """Filters that match nobody explain themselves and offer Reset."""
    _data()
    html = squash(
        client.get(
            URL, {"category": "efficiency", "conference": "999"}
        ).content.decode()
    )
    # An unknown conference is ignored, so the table still lists teams.
    assert "Alpha" in html
    html = squash(
        client.get(URL, {"category": "efficiency", "division": "fcs"}).content.decode()
    )
    assert "No teams match these filters" in html
    assert "Reset" in html


def test_filter_form_keeps_the_tab(client: Client) -> None:
    """The hidden category field means Apply stays on the current tab."""
    _data()
    html = squash(client.get(URL, {"category": "efficiency"}).content.decode())
    assert 'name="category"' in html
    assert 'value="efficiency"' in html


def test_query_count_does_not_grow_with_teams(
    client: Client, django_assert_max_num_queries: DjangoAssertNumQueries
) -> None:
    """A full page is a fixed handful of queries however many teams are listed."""
    _data()
    stat = StatDefinition.objects.get(key="team.off_ppa")
    season = Season.objects.get(year=2025)
    for index in range(20):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"Extra {index}")
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=index)
    with django_assert_max_num_queries(12):
        assert client.get(URL, {"category": "efficiency"}).status_code == 200
