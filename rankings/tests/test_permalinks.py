"""Tests for ranking permalinks: the canonical path, the copy link and view params."""

import html as html_lib

import pytest
from django.core.cache import cache
from django.test import Client
from django.test.utils import override_settings

from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from rankings.models import RankingConfig
from rankings.services.permalinks import canonical_path, permalink_url
from rankings.services.ranking_results import (
    build_results,
    choose_week,
    normalize_week,
    parse_poll,
    poll_weeks,
)
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import PollType
from stats.tests.factories import PollEntryFactory, PollFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

BASE = "https://cfb.example.com"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _poll(week: int, poll_type: str = PollType.AP) -> None:
    """Create a poll release for ``week`` with no entries."""
    PollFactory.create(season_id=SEASON, poll_type=poll_type, week=week)


def _login(client: Client, config: RankingConfig) -> Client:
    """Sign in as the ranking's owner."""
    assert config.owner is not None
    client.login(username=config.owner.username, password=DEFAULT_PASSWORD)
    return client


def test_canonical_path_survives_a_rename() -> None:
    """The path depends on the slug only, so a new title keeps the same link."""
    config = build_ranking().config
    before = canonical_path(config)
    config.title = "A new name"
    config.save()
    assert canonical_path(config) == before == f"/r/{config.slug}/"


@override_settings(APP_BASE_URL=BASE + "/")
def test_permalink_uses_app_base_url() -> None:
    """The full URL starts with ``APP_BASE_URL``, without a doubled slash."""
    config = build_ranking().config
    assert permalink_url(config) == f"{BASE}/r/{config.slug}/"


@override_settings(APP_BASE_URL=BASE)
def test_permalink_carries_poll_and_week() -> None:
    """A poll-limited view adds both parameters; postseason keeps its key."""
    config = build_ranking().config
    _poll(10)
    results = build_results(config, "10", "ap")
    assert permalink_url(config, results) == f"{BASE}/r/{config.slug}/?poll=ap&week=10"
    assert permalink_url(config, build_results(config, "10")).endswith("?week=10")


def test_postseason_week_param() -> None:
    """Postseason weeks use the ``postseason-N`` form in links."""
    config = build_ranking().config
    PollFactory.create(
        season_id=SEASON, poll_type=PollType.AP, week=1, season_type="postseason"
    )
    results = build_results(config)
    assert permalink_url(config, results).endswith("?week=postseason-1")
    assert build_results(config, "postseason-1").selected_week == results.selected_week


def test_no_polls_gives_the_bare_path() -> None:
    """With no poll stored there is nothing to add to the link."""
    config = build_ranking().config
    assert permalink_url(config, build_results(config)).endswith(f"/r/{config.slug}/")


def test_week_and_poll_parsing() -> None:
    """Numbers mean regular season; unknown polls mean all polls."""
    assert normalize_week("10") == "regular-10"
    assert normalize_week(" Postseason-1 ") == "postseason-1"
    assert parse_poll("AP") == "ap"
    assert parse_poll("nope") == ""
    build_ranking()
    _poll(2)
    _poll(10)
    chosen = choose_week(poll_weeks(SEASON), "10")
    assert chosen is not None
    assert chosen.week == 10


def test_poll_limits_weeks_and_columns() -> None:
    """Only the chosen poll's weeks and column remain."""
    config = build_ranking().config
    _poll(3, PollType.AP)
    _poll(5, PollType.COACHES)
    ap = build_results(config, "", "ap")
    assert [w.week for w in ap.weeks] == [3]
    assert [c.poll_type for c in ap.poll_columns] == ["ap"]
    both = build_results(config)
    assert [w.week for w in both.weeks] == [3, 5]
    assert len(both.poll_columns) == 3
    coaches = build_results(config, "", "coaches").selected_week
    assert coaches is not None
    assert coaches.week == 5


def test_poll_without_release_keeps_the_selector() -> None:
    """A poll nobody released still shows the form, so the viewer can switch back."""
    config = build_ranking().config
    _poll(3, PollType.AP)
    results = build_results(config, "", "cfp")
    assert results.weeks == ()
    assert results.has_polls


@override_settings(APP_BASE_URL=BASE)
def test_page_reproduces_the_shared_view(client: Client) -> None:
    """Opening ``?poll=ap&week=2`` shows that week's deltas and a matching copy link."""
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
    _login(client, fixture.config)
    url = f"/r/{fixture.config.slug}/?poll=ap&week=2"
    page = html_lib.unescape(squash(client.get(url).content.decode()))
    assert "2 places above the poll's #3" in page
    assert f'value="{BASE}/r/{fixture.config.slug}/?poll=ap&week=2"' in page
    assert 'data-copy-target="ranking-permalink"' in page
    assert "Coaches Poll Δ" not in page


def test_legacy_path_redirects_with_query(client: Client) -> None:
    """The old path moves permanently to the canonical one, keeping parameters."""
    config = build_ranking().config
    _login(client, config)
    response = client.get(f"/rankings/{config.slug}/?poll=ap&week=3")
    assert response.status_code == 301
    assert response["Location"] == f"/r/{config.slug}/?poll=ap&week=3"


def test_legacy_path_needs_sign_in(client: Client) -> None:
    """An anonymous visitor is sent to sign in, not told whether a ranking exists."""
    response = client.get("/rankings/anything/")
    assert response.status_code == 302
    assert "login" in response["Location"]


def test_canonical_path_permissions(client: Client) -> None:
    """Anonymous visitors sign in; a hidden ranking is 403 for other members."""
    config = build_ranking().config
    assert client.get(canonical_path(config)).status_code == 302
    _login(client, config)
    assert client.get(canonical_path(config)).status_code == 200
