"""Tests for the polls sync: types, pinning, empty polls and idempotence."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import Poll, PollEntry, PollType, SeasonType
from stats.services.sync_polls import classify_poll, parse_polls, sync_polls
from stats.services.sync_registry import GAMES, POLLS, SyncContext, SyncResult, registry
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

WEEK1_KICKOFF = datetime(2025, 8, 30, 19, 30, tzinfo=UTC)


class FakeClient:
    """Returns one body for ``/rankings`` and records the calls."""

    def __init__(self, body: JSONValue) -> None:
        """Remember the body to return."""
        self.body = body
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the body."""
        assert params is not None
        self.calls.append((endpoint, params))
        return self.body


@pytest.fixture(autouse=True)
def teams() -> None:
    """Store the two ranked FBS teams of ``rankings_example`` for 2025."""
    season = SeasonFactory.create(year=2025)
    for cfbd_id, school in ((1001, "Home State"), (1002, "Visitor Tech")):
        TeamSeasonFactory.create(
            team=TeamFactory.create(cfbd_id=cfbd_id, school=school), season=season
        )


@pytest.fixture
def body(cfbd_fixture: Callable[[str], JSONValue]) -> list[JSONValue]:
    """Return the ``rankings_example`` fixture as a mutable list."""
    value = cfbd_fixture("rankings_example")
    assert isinstance(value, list)
    return value


def _run(client: FakeClient, week: int | None = None) -> SyncResult:
    """Run the sync once for 2025."""
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=week,
    )
    return sync_polls(context)


def test_registered_after_games() -> None:
    """Polls depend on games so ``available_from`` has kickoffs to use."""
    spec = registry.get(POLLS)
    assert spec.sync is sync_polls
    assert spec.depends_on == (GAMES,)
    assert not spec.essential


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("AP Top 25", PollType.AP),
        ("AFCA Coaches Poll", PollType.COACHES),
        ("Playoff Committee Rankings", PollType.CFP),
        ("FCS Coaches Poll", None),
        ("Div II Coaches", None),
        ("Something Else", None),
    ],
)
def test_classify_poll(name: str, expected: PollType | None) -> None:
    """Only AP, Coaches and CFP polls are kept."""
    assert classify_poll(name) == expected


def test_full_season_is_one_call_and_stores_polls(body: list[JSONValue]) -> None:
    """A season run makes one call and stores AP, Coaches and CFP only."""
    client = FakeClient(body)
    result = _run(client)
    assert client.calls == [("/rankings", {"year": 2025})]
    assert Poll.objects.count() == 4
    assert set(Poll.objects.values_list("poll_type", flat=True)) == {
        PollType.AP,
        PollType.COACHES,
        PollType.CFP,
    }
    assert result.weeks == {1, 2}
    ap = Poll.objects.get(poll_type=PollType.AP, week=1)
    entry = PollEntry.objects.get(poll=ap, rank=1)
    assert (entry.team_season.team.cfbd_id, entry.points, entry.first_place_votes) == (
        1001,
        1500,
        40,
    )


def test_week_run_narrows_the_request(body: list[JSONValue]) -> None:
    """A week run asks for that regular-season week."""
    client = FakeClient(body)
    _run(client, week=2)
    assert client.calls[0][1] == {"year": 2025, "seasonType": "regular", "week": 2}


def test_rank_matched_by_school_name_when_id_is_missing(body: list[JSONValue]) -> None:
    """The Coaches rows in the fixture have no team id and match by name."""
    _run(FakeClient(body))
    coaches = Poll.objects.get(poll_type=PollType.COACHES)
    assert (
        PollEntry.objects.get(poll=coaches, rank=1).team_season.team.school
        == "Visitor Tech"
    )


def test_unknown_team_is_skipped_not_fatal(
    body: list[JSONValue], caplog: pytest.LogCaptureFixture
) -> None:
    """A ranked team with no team season is logged and skipped."""
    _run(FakeClient(body))
    ap2 = Poll.objects.get(poll_type=PollType.AP, week=2)
    assert PollEntry.objects.filter(poll=ap2).count() == 2
    assert "Unknown U" in caplog.text


def test_empty_cfp_poll_is_not_created(body: list[JSONValue]) -> None:
    """A CFP entry with no ranks (week 2) creates no poll."""
    _run(FakeClient(body))
    assert not Poll.objects.filter(
        poll_type=PollType.CFP, season_type=SeasonType.REGULAR
    ).exists()
    assert Poll.objects.filter(
        poll_type=PollType.CFP, season_type=SeasonType.POSTSEASON, week=1
    ).exists()


def test_available_from_is_first_kickoff_of_the_week(body: list[JSONValue]) -> None:
    """``available_from`` is the earliest kickoff of the poll's own week only."""
    season = SeasonFactory.create(year=2025)
    GameFactory.create(season=season, week=1, start_date=WEEK1_KICKOFF)
    GameFactory.create(
        season=season, week=1, start_date=datetime(2025, 8, 31, 0, 0, tzinfo=UTC)
    )
    GameFactory.create(
        season=season, week=2, start_date=datetime(2025, 9, 6, 0, 0, tzinfo=UTC)
    )
    _run(FakeClient(body))
    assert Poll.objects.get(poll_type=PollType.AP, week=1).available_from == (
        WEEK1_KICKOFF
    )
    assert Poll.objects.get(poll_type=PollType.AP, week=2).available_from == (
        datetime(2025, 9, 6, 0, 0, tzinfo=UTC)
    )
    # No postseason games are stored, so that poll has no upper bound.
    assert Poll.objects.get(season_type=SeasonType.POSTSEASON).available_from is None


def test_first_seen_at_never_moves(body: list[JSONValue]) -> None:
    """No lookahead: a later sync never makes a poll look newer.

    That holds even when the games, and so ``available_from``, change.
    """
    GameFactory.create(season_id=2025, week=1, start_date=WEEK1_KICKOFF)
    _run(FakeClient(body))
    poll = Poll.objects.get(poll_type=PollType.AP, week=1)
    seen = poll.first_seen_at
    Poll.objects.filter(pk=poll.pk).update(
        first_seen_at=datetime(2025, 8, 1, tzinfo=UTC)
    )
    GameFactory.create(
        season_id=2025, week=1, start_date=datetime(2025, 8, 29, tzinfo=UTC)
    )
    result = _run(FakeClient(body))
    poll.refresh_from_db()
    assert poll.first_seen_at == datetime(2025, 8, 1, tzinfo=UTC)
    assert poll.first_seen_at != seen
    assert poll.available_from == datetime(2025, 8, 29, tzinfo=UTC)
    assert result.weeks == {1}


def test_resync_unchanged_writes_nothing(body: list[JSONValue]) -> None:
    """A second run against the same source writes no rows."""
    _run(FakeClient(body))
    # Create the run first so its own INSERT is not counted.
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=FakeClient(body),  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    with CaptureQueriesContext(connection) as queries:
        result = sync_polls(context)
    assert result == SyncResult()
    writes = [
        q["sql"]
        for q in queries.captured_queries
        if q["sql"].startswith(("INSERT", "UPDATE", "DELETE"))
    ]
    assert writes == []


def test_changed_entry_is_updated(body: list[JSONValue]) -> None:
    """A revised point total updates the entry in place."""
    _run(FakeClient(body))
    week1 = body[0]
    assert isinstance(week1, dict)
    polls = week1["polls"]
    assert isinstance(polls, list)
    ap = polls[0]
    assert isinstance(ap, dict)
    ranks = ap["ranks"]
    assert isinstance(ranks, list)
    first = ranks[0]
    assert isinstance(first, dict)
    first["points"] = 1501
    result = _run(FakeClient(body))
    assert result.weeks == {1}
    assert (
        PollEntry.objects.get(poll__week=1, poll__poll_type=PollType.AP, rank=1).points
        == 1501
    )


def test_no_teams_stored_does_nothing(body: list[JSONValue]) -> None:
    """Without team seasons the sync makes no call and stores nothing."""
    client = FakeClient(body)
    context = SyncContext(
        run=SyncRunFactory.create(season=2024),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2024,
        week=None,
    )
    assert sync_polls(context) == SyncResult()
    assert client.calls == []


@pytest.mark.parametrize("payload", [{}, "x", [], [1, "a"], [{"week": 1}]])
def test_bad_payloads_store_nothing(payload: JSONValue) -> None:
    """Anything that is not a list of poll weeks yields no polls."""
    assert parse_polls(payload) == []
    assert _run(FakeClient(payload)) == SyncResult()
    assert Poll.objects.count() == 0


def _poll_queries(weeks: range) -> int:
    """Return the queries to store one AP poll for each of ``weeks``."""
    ranks: list[JSONValue] = [
        {"rank": 1, "teamId": 1001},
        {"rank": 2, "teamId": 1002},
    ]
    payload: list[JSONValue] = [
        {
            "week": week,
            "seasonType": "regular",
            "polls": [{"poll": "AP Top 25", "ranks": ranks}],
        }
        for week in weeks
    ]
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=FakeClient(payload),  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    with CaptureQueriesContext(connection) as queries:
        result = sync_polls(context)
    assert result.weeks == set(weeks)
    assert result.rows_upserted == 3 * len(weeks)
    return len(queries)


def test_queries_do_not_grow_with_polls() -> None:
    """Storing one new poll or several costs the same (#888)."""
    assert _poll_queries(range(1, 2)) == _poll_queries(range(2, 8))
