"""Tests for the search page, its live results and the header search box."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.tests.factories import (
    PlayerFactory,
    PlayerSeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

URL = "/search/"
PARTIAL = {"HX-Request-Type": "partial"}


def _signed_in(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a new user with ``traits`` and return it."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


@pytest.mark.parametrize(
    "traits",
    [None, {}, {"staff": True}],
    ids=["anonymous", "regular-user", "staff"],
)
def test_everyone_can_search(client: Client, traits: dict[str, bool] | None) -> None:
    """Search is public data: anonymous, owner-less users and staff all get 200.

    There is no owner or other-user case, because results are not per-user.
    """
    if traits is not None:
        client = _signed_in(client, **traits)
    TeamFactory.create(school="Alabama")
    response = client.get(URL, {"q": "alab"})
    assert response.status_code == 200
    assert "Alabama" in response.content.decode()


def test_full_page_has_form_and_results(client: Client) -> None:
    """Without htmx the page renders the form and the grouped hits."""
    TeamFactory.create(school="Alabama")
    PlayerFactory.create(name="Alabama Joe")
    html = squash(client.get(URL, {"q": "alabama"}).content.decode())
    assert 'role="search"' in html
    assert 'value="alabama"' in html
    assert "Teams" in html
    assert "Players" in html
    assert 'aria-live="polite"' in html


def test_partial_returns_only_the_results(client: Client) -> None:
    """Htmx gets the list without the layout, and the response varies on it."""
    TeamFactory.create(school="Alabama")
    response = client.get(URL, {"q": "alab"}, headers=PARTIAL)
    html = response.content.decode()
    assert "Alabama" in html
    assert "<html" not in html
    assert "HX-Request-Type" in response.headers["Vary"]


def test_player_row_shows_position_team_and_season(client: Client) -> None:
    """A player's row says who they play for, from their latest roster row."""
    row = PlayerSeasonFactory.create(player__name="Pat Example", position="QB")
    html = squash(client.get(URL, {"q": "pat ex"}, headers=PARTIAL).content.decode())
    assert "Pat Example" in html
    assert "QB" in html
    assert row.team_season.team.school in html


def test_no_match_says_so(client: Client) -> None:
    """A search with no hits shows an explanation, not a blank area."""
    html = client.get(URL, {"q": "zzzzzz"}, headers=PARTIAL).content.decode()
    assert "No teams or players match" in html


def test_short_query_prompts_for_more(client: Client) -> None:
    """One letter shows a hint and runs no search."""
    TeamFactory.create(school="Alabama")
    html = client.get(URL, {"q": "a"}, headers=PARTIAL).content.decode()
    assert "Keep typing" in html
    assert "Alabama" not in html


def test_empty_query_shows_nothing(client: Client) -> None:
    """The bare page has no results or hint."""
    html = client.get(URL, headers=PARTIAL).content.decode()
    assert "No teams" not in html
    assert "Keep typing" not in html


def test_query_is_escaped(client: Client) -> None:
    """Markup in the query is escaped in the echoed message."""
    html = client.get(URL, {"q": "<b>zz</b>"}, headers=PARTIAL).content.decode()
    assert "<b>zz" not in html
    assert "&lt;b&gt;zz" in html


def test_team_rows_link_to_their_conference_leaderboard(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: team hits stay clickable if the profile route is unavailable."""
    monkeypatch.setattr("stats.services.search._profile_url", lambda *_: None)
    season = TeamSeasonFactory.create(team__school="Alabama", season__year=2025)
    html = client.get(URL, {"q": "alabama"}, headers=PARTIAL).content.decode()
    href = f"/leaderboards/?season=2025&amp;division=fbs&amp;conference={season.conference_id}"
    assert f'href="{href}"' in html
    response = client.get(
        "/leaderboards/",
        {"season": 2025, "division": "fbs", "conference": season.conference_id},
    )
    assert response.status_code == 200


def test_player_rows_link_to_their_team_leaderboard(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: player hits stay clickable if the profile route is unavailable."""
    monkeypatch.setattr("stats.services.search._profile_url", lambda *_: None)
    row = PlayerSeasonFactory.create(
        player__name="Joe Smith", position="WR", team_season__season__year=2025
    )
    html = client.get(URL, {"q": "joe smith"}, headers=PARTIAL).content.decode()
    conference = row.team_season.conference_id
    href = (
        "/leaderboards/players/?season=2025&amp;division=fbs"
        f"&amp;conference={conference}&amp;position=WR"
    )
    assert f'href="{href}"' in html
    response = client.get(
        "/leaderboards/players/",
        {"season": 2025, "division": "fbs", "conference": conference, "position": "WR"},
    )
    assert response.status_code == 200


def test_profile_pages_win_when_they_exist(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once E11 registers the profile names, rows link to them by primary key."""
    team = TeamFactory.create(school="Alabama")
    real_reverse = reverse

    def fake_reverse(name: str, *, kwargs: dict[str, object] | None = None) -> str:
        """Resolve the future profile names; defer to Django for the rest."""
        if name == "stats:team-profile" and kwargs is not None:
            return f"/teams/{kwargs['pk']}/"
        return real_reverse(name, kwargs=kwargs)

    monkeypatch.setattr("stats.services.search.reverse", fake_reverse)
    html = client.get(URL, {"q": "alabama"}, headers=PARTIAL).content.decode()
    assert f'href="/teams/{team.pk}/"' in html


def test_rows_without_any_season_are_plain_text(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a profile route or a season there is nowhere to link, so no dead link."""
    monkeypatch.setattr("stats.services.search._profile_url", lambda *_: None)
    TeamFactory.create(school="Alabama")
    html = client.get(URL, {"q": "alabama"}, headers=PARTIAL).content.decode()
    assert "<a " not in html


def test_team_without_a_season_links_to_its_profile(client: Client) -> None:
    """The profile page handles a team with no season, so the hit still links."""
    team = TeamFactory.create(school="Alabama")
    html = client.get(URL, {"q": "alabama"}, headers=PARTIAL).content.decode()
    assert f'href="/teams/{team.pk}/"' in html


def test_header_search_on_every_page(client: Client) -> None:
    """The base layout carries the live search box and the mobile link."""
    html = squash(client.get("/accounts/login/").content.decode())
    assert 'hx-get="/search/"' in html
    assert 'hx-trigger="input changed delay:250ms, search"' in html
    assert 'role="combobox"' in html
    assert 'aria-label="Search teams and players"' in html
    assert 'href="/search/"' in html


def test_interactive_targets_meet_the_tap_size(client: Client) -> None:
    """The mobile search link and result rows use the 44 px classes."""
    TeamFactory.create(school="Alabama")
    html = squash(client.get("/accounts/login/").content.decode())
    assert "btn-icon md:hidden" in html
    assert "min-h-tap" in client.get(URL, {"q": "alab"}).content.decode()


def test_search_page_landmarks_have_distinct_names(client: Client) -> None:
    """The header box and the page box are different landmarks, so each is named."""
    html = client.get(URL, {"q": "a"}).content.decode()
    assert 'aria-label="Site search"' in squash(html)
    assert 'aria-label="Search page"' in squash(html)


def test_option_is_the_link_not_a_wrapper_around_one(client: Client) -> None:
    """Regression (#433): the link carries the option role, so no control nests another."""
    TeamFactory.create(school="Alabama")
    html = squash(client.get(URL, {"q": "alabama"}, headers=PARTIAL).content.decode())
    assert '<li role="none">' in html
    assert '<li role="option"' not in html
    assert 'role="option"' in html
    assert "data-search-option" in html
    link = html[html.index("<a ") : html.index("</a>")]
    assert 'role="option"' in link
    assert 'id="team-' in link


def test_option_without_a_link_stays_an_option(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hit with nowhere to link is still a keyboard-reachable, disabled option."""
    monkeypatch.setattr("stats.services.search._profile_url", lambda *_: None)
    TeamFactory.create(school="Alabama")
    html = squash(client.get(URL, {"q": "alabama"}, headers=PARTIAL).content.decode())
    assert "<a " not in html
    assert 'role="option"' in html
    assert 'aria-disabled="true"' in html
