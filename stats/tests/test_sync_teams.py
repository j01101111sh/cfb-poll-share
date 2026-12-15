"""Tests for the teams, conferences and season membership sync."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pytest_django.fixtures import Settings

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import Conference, Season, Team, TeamSeason
from stats.services import sync_teams as module
from stats.services import team_logos
from stats.services.cfbd_client import CfbdClient
from stats.services.sync_registry import TEAMS, SyncContext, registry
from stats.services.sync_teams import parse_conferences, parse_teams, sync_teams
from stats.services.team_logos import download_deferred_logos, pause_logo_downloads
from stats.tests.factories import SyncRunFactory, TeamFactory, TeamSeasonFactory

pytestmark = pytest.mark.django_db


class FakeClient:
    """Answers CFBD requests from recorded fixtures and counts the calls."""

    def __init__(self, bodies: dict[str, JSONValue]) -> None:
        """Remember the body to return for each endpoint."""
        self.bodies = bodies
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the canned body."""
        self.calls.append((endpoint, params))
        return self.bodies[endpoint]


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace logo downloads (network) with a recorder that "saves" every logo."""
    urls: list[str] = []

    def fake(team: Team, url: str) -> str:
        """Pretend the logo was saved."""
        urls.append(url)
        return f"team-logos/{team.cfbd_id}.png"

    monkeypatch.setattr(module, "download_logo", fake)
    return urls


@pytest.fixture
def client(cfbd_fixture: Callable[[str], JSONValue]) -> FakeClient:
    """Return a fake client serving the example conferences and teams."""
    return FakeClient(
        {
            "/conferences": cfbd_fixture("conferences_example"),
            "/teams": cfbd_fixture("teams_example"),
        }
    )


def _run(client: FakeClient, season: int = 2025, week: int | None = None) -> int:
    """Run the sync and return the rows it reports as written."""
    context = SyncContext(
        run=SyncRunFactory.create(season=season),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=season,
        week=week,
    )
    return sync_teams(context).rows_upserted


def test_registered_with_the_sync_registry() -> None:
    """The app registers this sync as the ``teams`` resource at startup."""
    assert registry.get(TEAMS).sync is sync_teams


def test_first_sync_creates_everything_with_two_calls(client: FakeClient) -> None:
    """One season costs two CFBD calls and yields teams, conferences and memberships."""
    written = _run(client)
    assert [call[0] for call in client.calls] == ["/conferences", "/teams"]
    assert client.calls[1][1] == {"year": 2025}
    assert Conference.objects.count() == 4
    assert Team.objects.count() == 4  # Division III team is skipped
    assert TeamSeason.objects.count() == 4
    assert Season.objects.filter(year=2025).exists()
    assert written == 4 + 4 + 4
    home = TeamSeason.objects.get(team__cfbd_id=101, season_id=2025)
    assert home.conference is not None
    assert home.conference.name == "Metro Conference"
    assert home.classification == "fbs"
    assert TeamSeason.objects.get(team__cfbd_id=103).classification == "fcs"


def test_unlisted_conference_leaves_the_team_unattached(client: FakeClient) -> None:
    """A team whose conference CFBD does not list gets a null conference."""
    _run(client)
    assert TeamSeason.objects.get(team__cfbd_id=104).conference is None


def test_resync_writes_nothing(client: FakeClient) -> None:
    """Running the same sync again changes no rows."""
    _run(client)
    assert _run(client) == 0


def test_team_fields_are_stored(client: FakeClient) -> None:
    """Identity fields come across, with nulls turned into empty strings."""
    _run(client)
    team = Team.objects.get(cfbd_id=103)
    assert (team.school, team.mascot, team.alternate_color) == (
        "Valley A&M",
        "Hawks",
        "",
    )
    assert team.alternate_names == ["Valley AM"]


def test_realignment_never_rewrites_a_past_season(client: FakeClient) -> None:
    """Moving a team in 2026 leaves its 2025 membership as it was."""
    _run(client, season=2025)
    teams = client.bodies["/teams"]
    assert isinstance(teams, list)
    moved = teams[0]
    assert isinstance(moved, dict)
    # A new list, so the 2025 body the first sync read is not mutated.
    client.bodies["/teams"] = [
        {**moved, "conference": "Coastal Conference"},
        *teams[1:],
    ]
    _run(client, season=2026)

    in_2025 = TeamSeason.objects.get(team__cfbd_id=101, season_id=2025)
    in_2026 = TeamSeason.objects.get(team__cfbd_id=101, season_id=2026)
    assert in_2025.conference is not None
    assert in_2026.conference is not None
    assert in_2025.conference.name == "Metro Conference"
    assert in_2026.conference.name == "Coastal Conference"


def test_resyncing_an_old_season_keeps_current_team_identity(
    client: FakeClient,
) -> None:
    """Backfilling 2024 does not overwrite the mascot a 2026 sync stored."""
    team = TeamFactory.create(cfbd_id=101, school="Home State", mascot="Modern Rams")
    TeamSeasonFactory.create(team=team, season__year=2026)
    _run(client, season=2024)
    team.refresh_from_db()
    assert team.mascot == "Modern Rams"
    assert TeamSeason.objects.filter(team=team, season_id=2024).exists()


def test_logos_download_once(client: FakeClient, logo_downloads: list[str]) -> None:
    """Only the first https logo is fetched, and not again on a later sync."""
    _run(client)
    # Team 104's only logo is http, which the real downloader refuses; the fake
    # records it, so the filter under test is "has a URL and no stored logo".
    assert sorted(logo_downloads) == [
        "http://logos.example.com/104.png",
        "https://logos.example.com/101.png",
        "https://logos.example.com/102.png",
    ]
    assert Team.objects.get(cfbd_id=101).logo_path == "team-logos/101.png"
    logo_downloads.clear()
    _run(client)
    assert logo_downloads == []


def test_paused_logo_downloads_are_deferred(
    client: FakeClient, logo_downloads: list[str]
) -> None:
    """Regression: a seed that restores a logos archive must not hit the CDN first."""
    with pause_logo_downloads() as deferred:
        _run(client)
    assert logo_downloads == []
    assert Team.objects.get(cfbd_id=101).logo_path == ""
    assert deferred[101] == "https://logos.example.com/101.png"


def test_deferred_download_skips_teams_the_archive_restored(
    client: FakeClient, logo_downloads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only teams still without a logo after the restore are fetched."""
    with pause_logo_downloads() as deferred:
        _run(client)
    Team.objects.filter(cfbd_id=101).update(logo_path="team-logos/101.png")
    fetched: list[int] = []

    def fake(team: Team, url: str) -> str:
        """Pretend the logo was saved."""
        fetched.append(team.cfbd_id)
        return f"team-logos/{team.cfbd_id}.png"

    monkeypatch.setattr(team_logos, "download_logo", fake)
    assert download_deferred_logos(deferred) == len(fetched)
    assert 101 not in fetched
    assert {102, 104} <= set(fetched)


def test_failed_logo_is_retried_next_sync(
    client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed download leaves the path blank so the next sync tries again."""
    monkeypatch.setattr(module, "download_logo", lambda team, url: None)
    _run(client)
    assert Team.objects.get(cfbd_id=101).logo_path == ""


def test_week_run_skips_when_season_is_synced(client: FakeClient) -> None:
    """A weekly run makes no CFBD calls once the season's teams exist."""
    _run(client)
    client.calls.clear()
    assert _run(client, week=3) == 0
    assert client.calls == []


def test_week_run_syncs_when_season_is_empty(client: FakeClient) -> None:
    """A weekly run on an empty season still loads the teams."""
    assert _run(client, week=1) > 0


def test_empty_teams_response_writes_nothing(client: FakeClient) -> None:
    """If CFBD returns no FBS/FCS teams, nothing is stored."""
    client.bodies["/teams"] = []
    assert _run(client) == 0
    assert TeamSeason.objects.count() == 0


def test_parsers_skip_malformed_rows() -> None:
    """Rows missing an id or name are dropped; a non-list body gives nothing."""
    assert parse_conferences({"oops": 1}) == []
    assert parse_conferences([{"id": "x", "name": "A"}, {"id": 1}, 5]) == []
    assert parse_teams([{"id": True, "school": "A", "classification": "fbs"}]) == []
    assert parse_teams([{"id": 1, "school": "A"}]) == []
    conferences = parse_conferences(
        [
            {"id": 1, "name": "A"},
            {"id": 1, "name": "Dup"},
            {"id": 2, "name": "B", "classification": "ii"},
        ]
    )
    assert [(c.name, c.classification) for c in conferences] == [
        ("A", ""),
        ("B", "other"),
    ]


def test_client_type_matches_the_real_client() -> None:
    """The sync only needs ``get`` from the client, which the real one has."""
    assert hasattr(CfbdClient, "get")


def test_media_root_is_on_the_data_volume(settings: Settings) -> None:
    """Logos are stored under DATA_DIR so they survive container restarts."""
    assert Path(settings.MEDIA_ROOT).parent == Path(settings.DATA_DIR)
