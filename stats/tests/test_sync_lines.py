"""Tests for the betting lines sync and the sign convention."""

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
import time_machine

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import BettingLine, SeasonType
from stats.services.sync_lines import (
    LineSignMismatchError,
    parse_lines,
    spread_matches,
    sync_lines,
)
from stats.services.sync_registry import GAMES, LINES, SyncContext, SyncResult, registry
from stats.tests.factories import GameFactory, SeasonFactory, SyncRunFactory

pytestmark = pytest.mark.django_db

HOME, AWAY = "Home State", "Away Tech"


class FakeClient:
    """Answers ``/lines`` requests per season type and records the calls."""

    def __init__(self, bodies: dict[str, JSONValue]) -> None:
        """Remember the body to return for each season type."""
        self.bodies = bodies
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the body for its season type."""
        assert params is not None
        self.calls.append((endpoint, params))
        return self.bodies.get(params["seasonType"], [])


@pytest.fixture(autouse=True)
def games() -> None:
    """Store the two ``lines_example`` games for 2025."""
    season = SeasonFactory.create(year=2025)
    GameFactory.create(cfbd_id=401752677, season=season, week=1)
    GameFactory.create(cfbd_id=401752678, season=season, week=1)


@pytest.fixture
def body(cfbd_fixture: Callable[[str], JSONValue]) -> list[JSONValue]:
    """Return the ``lines_example`` rows as a mutable list."""
    rows = cfbd_fixture("lines_example")
    assert isinstance(rows, list)
    return rows


def _run(client: FakeClient, week: int | None = None) -> SyncResult:
    """Run the sync once."""
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=week,
    )
    return sync_lines(context)


def _line(rows: list[JSONValue], game: int, provider: int) -> dict[str, JSONValue]:
    """Return one provider entry of one game in the fixture body."""
    row = rows[game]
    assert isinstance(row, dict)
    lines = row["lines"]
    assert isinstance(lines, list)
    entry = lines[provider]
    assert isinstance(entry, dict)
    return entry


def test_registered_after_games() -> None:
    """The lines resource depends on games so game rows exist first."""
    spec = registry.get(LINES)
    assert spec.sync is sync_lines
    assert spec.depends_on == (GAMES,)
    assert registry.names().index(GAMES) < registry.names().index(LINES)


def test_stores_every_provider_and_skips_unstored_games(body: list[JSONValue]) -> None:
    """Six lines are stored; the game we do not have is skipped."""
    result = _run(FakeClient({"regular": body}))
    assert result.rows_upserted == 6
    assert result.weeks == frozenset({1})
    assert BettingLine.objects.count() == 6


def test_home_perspective_sign_is_kept(body: list[JSONValue]) -> None:
    """A home favorite is negative and an away favorite is positive."""
    _run(FakeClient({"regular": body}))
    home_fav = BettingLine.objects.get(game__cfbd_id=401752677, provider="consensus")
    away_fav = BettingLine.objects.get(game__cfbd_id=401752678, provider="Book A")
    assert home_fav.spread == Decimal("-7.00")
    assert home_fav.spread_open == Decimal("-6.50")
    assert home_fav.total == Decimal("55.50")
    assert home_fav.home_moneyline == -280
    assert away_fav.spread == Decimal("3.00")


def test_missing_values_are_null(body: list[JSONValue]) -> None:
    """A provider with a total but no spread stores a null spread."""
    _run(FakeClient({"regular": body}))
    row = BettingLine.objects.get(game__cfbd_id=401752678, provider="Book C")
    assert row.spread is None
    assert row.total == Decimal("46.50")


@pytest.mark.parametrize(
    ("spread", "formatted", "expected"),
    [
        ("-7.5", f"{HOME} -7.5", True),
        ("7.5", f"{AWAY} -7.5", True),
        ("7.5", f"{HOME} -7.5", False),  # sign flipped: the bug we guard against
        ("-7.5", f"{AWAY} -7.5", False),
        ("-7.5", "Home State -7", False),
        ("3", f"{HOME} +3", True),
        ("-3", f"{AWAY} +3", True),
        ("0", "EVEN", True),
        ("0", "PICK", True),
        ("0", f"{HOME} 0", True),
        ("-1", "EVEN", False),
        ("-7.5", "Somebody Else -7.5", False),
        ("-7.5", "garbage", False),
    ],
)
def test_spread_matches(spread: str, formatted: str, expected: bool) -> None:
    """The sign convention: negative spread means the home team is favored."""
    assert spread_matches(Decimal(spread), formatted, HOME, AWAY) is expected


def test_sign_mismatch_stores_good_rows_then_fails(body: list[JSONValue]) -> None:
    """A flipped sign is not stored and fails the run after the rest are saved."""
    _line(body, 0, 1)["spread"] = 7.5  # "Home State -7.5" with a flipped sign
    with pytest.raises(LineSignMismatchError, match="1 betting lines"):
        _run(FakeClient({"regular": body}))
    assert BettingLine.objects.count() == 5
    assert (
        not BettingLine.objects.filter(provider="Book A", game__week=1)
        .filter(game__cfbd_id=401752677)
        .exists()
    )


def test_spread_without_formatted_spread_is_stored(body: list[JSONValue]) -> None:
    """The sign cannot be checked without formattedSpread; the row is kept."""
    _line(body, 0, 1)["formattedSpread"] = None
    _run(FakeClient({"regular": body}))
    assert BettingLine.objects.count() == 6


def test_unchanged_resync_writes_nothing(body: list[JSONValue]) -> None:
    """A second fetch with the same numbers appends no rows."""
    client = FakeClient({"regular": body})
    _run(client)
    result = _run(client)
    assert result.rows_upserted == 0
    assert result.weeks == frozenset()
    assert BettingLine.objects.count() == 6


def test_changed_line_appends_and_keeps_history(body: list[JSONValue]) -> None:
    """A moved line adds a row with its own fetch time; the old row stays."""
    client = FakeClient({"regular": body})
    with time_machine.travel(datetime(2025, 8, 27, 12, tzinfo=UTC), tick=False):
        _run(client)
    _line(body, 0, 0)["spread"] = -9.0
    _line(body, 0, 0)["formattedSpread"] = "Home State -9"
    with time_machine.travel(datetime(2025, 8, 28, 12, tzinfo=UTC), tick=False):
        result = _run(client)
    assert result.rows_upserted == 1
    rows = BettingLine.objects.filter(
        game__cfbd_id=401752677, provider="consensus"
    ).order_by("fetched_at")
    assert [r.spread for r in rows] == [Decimal("-7.00"), Decimal("-9.00")]
    assert [r.fetched_at.day for r in rows] == [27, 28]


def test_full_season_costs_two_calls(body: list[JSONValue]) -> None:
    """A whole season asks for the regular season and the postseason."""
    client = FakeClient({"regular": body})
    _run(client)
    assert [(c[0], c[1]["seasonType"]) for c in client.calls] == [
        ("/lines", SeasonType.REGULAR.value),
        ("/lines", SeasonType.POSTSEASON.value),
    ]


def test_week_run_costs_one_call(body: list[JSONValue]) -> None:
    """A week run makes one regular-season call with the week."""
    client = FakeClient({"regular": body})
    _run(client, week=1)
    assert len(client.calls) == 1
    assert client.calls[0][1] == {"year": 2025, "seasonType": "regular", "week": 1}


def test_parse_skips_rows_without_id_or_provider() -> None:
    """Malformed rows and provider entries are skipped."""
    payload: JSONValue = [
        {"homeTeam": "A", "awayTeam": "B", "lines": []},
        {"id": 1, "homeTeam": "A", "awayTeam": "B", "lines": [{"spread": 1}, "x"]},
        {"id": 2, "homeTeam": "A", "awayTeam": "B", "lines": [{"provider": "P"}]},
        "not an object",
    ]
    records = parse_lines(payload)
    assert [(r.game_cfbd_id, r.provider) for r in records] == [(2, "P")]


def test_non_list_payload_parses_to_nothing() -> None:
    """A body that is not a list yields no records."""
    assert parse_lines({"error": "nope"}) == []
