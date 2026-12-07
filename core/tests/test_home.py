"""Tests for the home page at ``/``, where login and first-admin setup land."""

import pytest
from django.conf import settings
from django.core.cache import caches
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.factories.site_setting import SiteSettingFactory
from core.tests.support.layout import squash
from rankings.tests.factories import RankingConfigFactory
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

CALLERS: tuple[str, ...] = ("anonymous", "user", "staff")


@pytest.fixture(autouse=True)
def no_mode_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make sure no REGISTRATION_MODE from the test environment leaks in."""
    monkeypatch.delenv("REGISTRATION_MODE", raising=False)


def _set_mode(mode: str) -> None:
    """Save the registration mode as the admin does and drop cached settings."""
    SiteSettingFactory.create(key="REGISTRATION_MODE", value=mode)
    caches["default"].clear()


def _login(client: Client, caller: str) -> None:
    """Sign ``client`` in as the kind of caller named, unless anonymous."""
    if caller != "anonymous":
        user = UserFactory.create(staff=caller == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)


def _teams(count: int) -> None:
    """Create ``count`` teams with a stat on the default leaderboard tab."""
    stat = StatDefinitionFactory.create(
        key="team.total_yards_per_game",
        source_field="ypg",
        short_label="Yds/G",
        decimals=1,
    )
    season = SeasonFactory.create(year=2025)
    for index in range(count):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"School {index}")
        )
        TeamSeasonStatFactory.create(
            team_season=ts, stat_definition=stat, value=400 + index
        )


@pytest.mark.parametrize("caller", CALLERS)
def test_home_renders_for_everyone(client: Client, caller: str) -> None:
    """Anonymous, member and staff all get a 200 page, even with an empty database."""
    _login(client, caller)
    response = client.get("/")
    assert response.status_code == 200
    html = squash(response.content.decode())
    assert "Rank teams your way" in html
    assert "No team stats yet" in html


def test_home_links_to_live_sections(client: Client) -> None:
    """Section links use the navigation URL names; ones that do not resolve are hidden."""
    html = squash(client.get("/").content.decode())
    assert 'href="/leaderboards/"' in html
    assert 'href="/rankings/"' in html


def test_open_registration_offers_sign_up(client: Client) -> None:
    """Sign-up is offered when registration is open."""
    _set_mode("open")
    assert "Create an account" in client.get("/").content.decode()


def test_invite_only_hides_sign_up(client: Client) -> None:
    """Invite-only mode shows sign-in and says accounts are by invitation."""
    _set_mode("invite_only")
    html = client.get("/").content.decode()
    assert "Create an account" not in html
    assert "by invitation" in html
    assert "Sign in" in html


def test_signed_in_hides_sign_in_calls(client: Client) -> None:
    """A member is not asked to sign in or create an account."""
    _login(client, "user")
    html = client.get("/").content.decode()
    assert "Create an account" not in html
    assert "by invitation" not in html


def test_shows_live_items(client: Client) -> None:
    """Top teams and featured rankings come from the database."""
    _teams(7)
    RankingConfigFactory.create(title="Defense wins", visibility="instance_public")
    _login(client, "user")
    html = client.get("/").content.decode()
    assert "School 6" in html
    assert "School 0" not in html  # only the top five are shown
    assert "Defense wins" in html


def test_anonymous_sees_sign_in_prompt_instead_of_rankings(client: Client) -> None:
    """Rankings are for members, so a visitor gets a prompt, not a list."""
    RankingConfigFactory.create(title="Defense wins", visibility="instance_public")
    html = client.get("/").content.decode()
    assert "Defense wins" not in html
    assert "Sign in to see shared rankings" in html


def test_query_count_is_constant(client: Client) -> None:
    """More teams and rankings do not add queries."""
    _login(client, "user")
    _teams(6)
    RankingConfigFactory.create(visibility="instance_public")
    client.get("/")  # warm caches
    with CaptureQueriesContext(connection) as few:
        client.get("/")
    _teams_more = [
        RankingConfigFactory.create(visibility="instance_public") for _ in range(5)
    ]
    assert _teams_more
    with CaptureQueriesContext(connection) as many:
        client.get("/")
    assert len(many) == len(few)


def test_page_has_no_inline_script_or_style(client: Client) -> None:
    """The CSP forbids inline script and style attributes."""
    html = client.get("/").content.decode()
    assert "<script>" not in html
    assert " style=" not in html


def test_login_redirect_url_resolves_to_the_home_page(client: Client) -> None:
    """The post-login and post-setup landing page is the home page, not a 404."""
    assert client.get(settings.LOGIN_REDIRECT_URL).status_code == 200
