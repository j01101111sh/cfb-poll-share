"""Tests for the download links on exportable pages (E11-05)."""

from urllib.parse import parse_qs, urlparse

import pytest
from django.http import QueryDict
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services.export_links import export_links
from predictions.tests.factories import PredictiveModelFactory
from stats.services.team_codes import team_path
from stats.tests.factories import TeamSeasonFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def test_links_keep_filters_and_drop_paging() -> None:
    """Filters ride along; paging and a stale format do not."""
    query = QueryDict("season=2025&conference=7&page=3&excluded_page=2&format=json&x=")
    csv_link, json_link = export_links("stats:leaderboard-export", query)
    assert (csv_link.label, json_link.label) == ("CSV", "JSON")
    parsed = urlparse(csv_link.href)
    assert parsed.path == "/leaderboards/export/"
    assert parse_qs(parsed.query) == {
        "season": ["2025"],
        "conference": ["7"],
        "format": ["csv"],
    }
    assert parse_qs(urlparse(json_link.href).query)["format"] == ["json"]


def test_leaderboard_shows_links_to_members_only() -> None:
    """The page is public, but only a signed-in member sees the download links."""
    from stats.tests.test_leaderboard_export import _teams

    _teams()
    anonymous = Client().get("/leaderboards/", {"category": "efficiency"})
    assert b"Download this data" not in anonymous.content
    user = UserFactory.create()
    member = Client()
    member.login(username=user.username, password=DEFAULT_PASSWORD)
    html = member.get("/leaderboards/", {"category": "efficiency"}).content.decode()
    assert "Download this data" in html
    assert "/leaderboards/export/?category=efficiency&amp;format=csv" in html


def test_team_profile_links_the_chosen_season() -> None:
    """The profile's link names the season on the page."""
    team = TeamSeasonFactory.create()
    user = UserFactory.create()
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    html = client.get(team_path(team.team)).content.decode()
    export = f"/teams/{team.team_id}/games/export/?season={team.season_id}"
    assert export in html


def test_game_log_page_links_to_its_export() -> None:
    """The model's game log offers CSV and JSON for the same filters."""
    model = PredictiveModelFactory.create()
    client = Client()
    assert model.owner is not None
    client.login(username=model.owner.username, password=DEFAULT_PASSWORD)
    html = client.get(
        f"/models/{model.slug}/games/", {"outcome": "correct"}
    ).content.decode()
    assert f"/models/{model.slug}/games/export/?outcome=correct&amp;format=json" in html
