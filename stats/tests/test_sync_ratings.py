"""Tests for the ratings sync: snapshots, write-once pinning and call counts."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.utils import timezone

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import RatingSystem, SeasonType, TeamRating
from stats.services.sync_ratings import (
    ENDPOINTS,
    parse_ratings,
    resolve_release,
    sync_ratings,
)
from stats.services.sync_registry import GAMES, RATINGS, SyncContext, registry
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

FIXTURES = {
    "/ratings/sp": "ratings_sp_example",
    "/ratings/fpi": "ratings_fpi_example",
    "/ratings/srs": "ratings_srs_example",
    "/ratings/elo": "ratings_elo_example",
}


class FakeClient:
    """Serves one recorded body per ratings endpoint and records the calls."""

    def __init__(self, bodies: dict[str, JSONValue]) -> None:
        """Remember the bodies by endpoint."""
        self.bodies = bodies
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return that endpoint's body."""
        assert params is not None
        self.calls.append((endpoint, params))
        return self.bodies[endpoint]


@pytest.fixture(autouse=True)
def teams() -> None:
    """Store the two rated teams of the example fixtures for 2025."""
    season = SeasonFactory.create(year=2025)
    for cfbd_id, school in ((1001, "Home State"), (1002, "Coastal Tech")):
        TeamSeasonFactory.create(
            team=TeamFactory.create(cfbd_id=cfbd_id, school=school), season=season
        )


@pytest.fixture
def client(cfbd_fixture: Callable[[str], JSONValue]) -> FakeClient:
    """Return a client serving the four example ratings bodies."""
    return FakeClient({path: cfbd_fixture(name) for path, name in FIXTURES.items()})


def _context(client: FakeClient, week: int | None) -> SyncContext:
    """Build a 2025 sync context around the fake client."""
    return SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=week,
    )


def _run(client: FakeClient, week: int | None = None) -> int:
    """Run the sync once for 2025 and return the rows written."""
    return sync_ratings(_context(client, week)).rows_upserted


def test_registered_with_four_calls_per_run() -> None:
    """The resource depends on games and states its quota cost."""
    spec = registry._specs[RATINGS]  # inspecting the registry
    assert spec.depends_on == (GAMES,)
    assert spec.season_calls == spec.week_calls == len(ENDPOINTS) == 4
    assert not spec.essential


def test_parse_skips_rows_without_team_or_number(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """The national-average row (no team) is skipped."""
    parsed = parse_ratings(cfbd_fixture("ratings_fpi_example"), "/ratings/fpi", "fpi")
    assert parsed == {"Home State": 21.3, "Coastal Tech": -1.5, "Unknown Academy": 3.0}


def test_stores_one_snapshot_per_system(client: FakeClient) -> None:
    """Each system gets a row per matched team, labelled with the run's week."""
    assert _run(client, week=5) == 8
    assert [call[0] for call in client.calls] == list(FIXTURES)
    assert all(call[1] == {"year": 2025} for call in client.calls)
    rows = TeamRating.objects.filter(
        system=RatingSystem.FPI, team_season__team__school="Home State"
    ).get()
    assert (rows.season_type, rows.week, rows.value) == (SeasonType.REGULAR, 5, 21.3)
    assert rows.available_from == rows.first_seen_at


def test_unmatched_team_is_skipped(client: FakeClient) -> None:
    """A rated team we have no season row for is skipped, not stored."""
    _run(client, week=1)
    assert TeamRating.objects.filter(system=RatingSystem.FPI).count() == 2


def test_national_averages_row_is_skipped_without_a_warning(
    client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """CFBD's nationalAverages pseudo-team is logged at info; real unknowns warn."""
    sp = client.bodies["/ratings/sp"]
    assert isinstance(sp, list)
    client.bodies["/ratings/sp"] = [
        *sp,
        {"team": "nationalAverages", "rating": 0.0},
        {"team": "Nowhere State", "rating": 1.0},
    ]
    with caplog.at_level("INFO"):
        _run(client, week=1)
    assert "Skipping the national averages row (sp)" in caplog.text
    assert not [
        r
        for r in caplog.records
        if r.levelname == "WARNING" and "nationalAverages" in r.getMessage()
    ]
    assert "'Nowhere State'" in caplog.text
    assert not TeamRating.objects.filter(
        team_season__team__school__iexact="nationalAverages"
    ).exists()


def test_snapshot_is_write_once(client: FakeClient) -> None:
    """A rerun in the same week keeps the first value and first_seen_at."""
    _run(client, week=3)
    first = {r.pk: (r.value, r.first_seen_at) for r in TeamRating.objects.all()}
    client.bodies["/ratings/elo"] = [
        {"team": "Home State", "elo": 1999},
        {"team": "Coastal Tech", "elo": 1000},
    ]
    assert _run(client, week=3) == 0
    assert {r.pk: (r.value, r.first_seen_at) for r in TeamRating.objects.all()} == first


def test_new_week_is_a_new_snapshot(client: FakeClient) -> None:
    """The next week stores its own rows and leaves the earlier ones alone."""
    _run(client, week=3)
    assert _run(client, week=4) == 8
    assert TeamRating.objects.count() == 16


def test_whole_season_run_is_labelled_by_the_latest_started_game() -> None:
    """A whole-season run uses the latest game that has kicked off."""
    now = timezone.now()
    season = SeasonFactory.create(year=2025)
    GameFactory.create(
        season=season,
        season_type=SeasonType.REGULAR,
        week=4,
        start_date=now - timedelta(days=9),
    )
    GameFactory.create(
        season=season,
        season_type=SeasonType.POSTSEASON,
        week=1,
        start_date=now - timedelta(days=1),
    )
    GameFactory.create(
        season=season,
        season_type=SeasonType.POSTSEASON,
        week=2,
        start_date=now + timedelta(days=5),
    )
    context = _context(FakeClient({}), None)
    release = resolve_release(context)
    assert (release.season_type, release.week) == (SeasonType.POSTSEASON, 1)


def test_whole_season_run_with_no_games_is_week_zero() -> None:
    """Before any game has been played the label is regular-season week 0."""
    context = _context(FakeClient({}), None)
    release = resolve_release(context)
    assert (release.season_type, release.week) == (SeasonType.REGULAR, 0)


def test_empty_body_stores_nothing(client: FakeClient) -> None:
    """A system that answers with no usable rows writes nothing."""
    client.bodies = {key: [] for key in FIXTURES}
    assert _run(client, week=2) == 0
    assert not TeamRating.objects.exists()


def test_empty_list_warning_says_so(
    client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """An empty answer is named as such in the warning."""
    client.bodies = {key: [] for key in FIXTURES}
    with caplog.at_level("WARNING"):
        _run(client, week=2)
    assert (
        "/ratings/fpi returned no ratings for 2025: the response is an empty list"
        in (caplog.text)
    )


def test_unreadable_rows_warning_names_the_fields(
    client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Rows without the rating field are reported with the keys they do have."""
    rows: JSONValue = [{"team": "Home State", "score": 3}]
    client.bodies = dict.fromkeys(FIXTURES, rows)
    with caplog.at_level("WARNING"):
        _run(client, week=2)
    assert "1 rows but none with a team and a numeric 'fpi'" in caplog.text
    assert "['score', 'team']" in caplog.text


def test_available_from_is_when_we_stored_it(client: FakeClient) -> None:
    """A backfilled snapshot is available from now, never from the past."""
    before = datetime.now(UTC)
    _run(client, week=1)
    assert all(r.available_from >= before for r in TeamRating.objects.all())
