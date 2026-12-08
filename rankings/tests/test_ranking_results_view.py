"""Tests for the results section of the ranking page."""

import html as html_lib

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from rankings.models import RankingConfig, Visibility
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import PollEntry, PollType
from stats.tests.factories import PollEntryFactory, PollFactory, TeamRatingFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


PARTIAL = {"HX-Request-Type": "partial"}


def _url(config: RankingConfig, **query: str) -> str:
    """Return the ranking page URL."""
    url = reverse("rankings:detail", kwargs={"slug": config.slug})
    return f"{url}?week={query['week']}" if "week" in query else url


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user``."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_owner_sees_table_bars_and_deltas(client: Client) -> None:
    """The owner gets ranked rows, contribution bars and poll deltas."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    poll = PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=3)
    PollEntryFactory.create(poll=poll, team_season=fixture.teams["Alpha"], rank=4)
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    response = client.get(_url(fixture.config))
    assert response.status_code == 200
    html = squash(response.content.decode())
    assert "Alpha" in html
    assert "▲3" in html
    assert "NR" in html
    assert "<svg" in html
    assert "fill-success" in html
    assert "fill-danger" in html
    assert "Week 3" in html
    assert "AP Top 25" in html
    assert 'style="' not in html


def test_week_selector_changes_the_poll(client: Client) -> None:
    """Choosing an earlier week compares with that week's poll, as of that week."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(
        fixture,
        1,
        week_start(1),
        {"Alpha": (500, 0), "Bravo": (400, 1), "Charlie": (300, 2)},
    )
    add_game(
        fixture,
        2,
        week_start(2),
        {"Alpha": (100, 3), "Bravo": (400, 1), "Charlie": (600, 0)},
    )
    for week, rank in ((2, 3), (3, 1)):
        poll = PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=week)
        PollEntryFactory.create(
            poll=poll, team_season=fixture.teams["Alpha"], rank=rank
        )
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    default = html_lib.unescape(
        squash(client.get(_url(fixture.config)).content.decode())
    )
    assert "same place as the poll's #1" in default
    assert "Ranked on season-to-date stats." in default
    earlier = html_lib.unescape(
        squash(client.get(_url(fixture.config, week="regular-2")).content.decode())
    )
    assert "2 places above the poll's #3" in earlier
    assert "Ranked as of Week 2" in earlier
    assert '<option value="regular-2" selected>' in earlier.replace("\n", "")


def test_partial_returns_only_the_results(client: Client) -> None:
    """Htmx gets the results without the layout, varying on the header."""
    fixture = build_ranking()
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    response = client.get(_url(fixture.config), headers=PARTIAL)
    html = response.content.decode()
    assert "<html" not in html
    assert "Alpha" in html
    assert "HX-Request-Type" in response["Vary"]


def test_no_polls_message(client: Client) -> None:
    """Without polls the page says so and still ranks."""
    fixture = build_ranking()
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    html = client.get(_url(fixture.config)).content.decode()
    assert "nothing to compare with" in html
    assert "Alpha" in html


def test_deleted_owner_shows_former_member(client: Client) -> None:
    """A ranking whose owner was deleted names "Former member"."""
    fixture = build_ranking()
    User.objects.filter(pk=fixture.config.owner_id).delete()
    fixture.config.refresh_from_db()
    _login(client, UserFactory.create())
    assert "Former member" in client.get(_url(fixture.config)).content.decode()


@pytest.mark.parametrize(
    ("who", "status"),
    [("anonymous", 302), ("owner", 200), ("other", 200), ("staff", 200)],
)
def test_access_for_a_visible_ranking(client: Client, who: str, status: int) -> None:
    """Visible rankings open for every signed-in member; anonymous signs in."""
    fixture = build_ranking()
    users = {
        "owner": fixture.config.owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
    }
    if who != "anonymous":
        _login(client, users[who])  # ty: ignore[invalid-argument-type]  # factory users are set
    assert client.get(_url(fixture.config)).status_code == status


@pytest.mark.parametrize(
    ("who", "status"),
    [("anonymous", 302), ("owner", 200), ("other", 403), ("staff", 200)],
)
def test_access_for_a_hidden_ranking(client: Client, who: str, status: int) -> None:
    """A staff-hidden ranking stays open to its owner and staff only."""
    fixture = build_ranking(hidden_by_staff=True)
    users = {
        "owner": fixture.config.owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
    }
    if who != "anonymous":
        _login(client, users[who])  # ty: ignore[invalid-argument-type]  # factory users are set
    assert client.get(_url(fixture.config)).status_code == status


def test_page_never_changes_poll_data(client: Client) -> None:
    """Viewing a ranking is read-only."""
    fixture = build_ranking()
    before = PollEntry.objects.count()
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    client.get(_url(fixture.config))
    assert PollEntry.objects.count() == before


def test_as_of_page_names_unavailable_stats_and_empty_weeks(client: Client) -> None:
    """A past week says it is as-of, lists stats it cannot use, and warns when empty."""
    fixture = build_ranking()  # stats with no box-score source
    for week in (2, 3):
        PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=week)
    add_game(fixture, 2, week_start(2), {"Alpha": (1.0, 1.0)})
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    page = html_lib.unescape(
        squash(client.get(_url(fixture.config, week="regular-2")).content.decode())
    )
    assert "Ranked as of Week 2" in page
    assert "Not available as of a past week" in page
    assert "Points" in page
    assert "Allowed" in page
    assert "No games with box scores were played before this week" in page


def test_ratings_appear_in_the_table_and_the_page_says_they_are_comparison_only(
    client: Client,
) -> None:
    """A stored rating adds a delta column and a rank-and-value cell."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=3)
    TeamRatingFactory.create(
        season_id=SEASON, team_season=fixture.teams["Alpha"], week=3, value=18.4
    )
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    html = squash(client.get(_url(fixture.config)).content.decode())
    assert "SP+ Δ" in html
    assert "SP+ rating" in html
    assert "#1 · 18.4" in html
    assert "never change this ranking" in html
    assert 'style="' not in html


def test_ratings_are_not_in_the_csv_export(client: Client) -> None:
    """Ratings are CFBD data: they are shown on the page but never exported."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=3)
    TeamRatingFactory.create(
        season_id=SEASON, team_season=fixture.teams["Alpha"], week=3, value=18.4
    )
    _login(client, fixture.config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    url = reverse("rankings:export", kwargs={"slug": fixture.config.slug})
    response = client.get(url)
    body = b"".join(response.streaming_content).decode()  # ty: ignore[missing-attribute]  # streaming response
    assert response.status_code == 200
    assert "18.4" not in body
    assert "sp" not in body.splitlines()[0].lower().split(",")
