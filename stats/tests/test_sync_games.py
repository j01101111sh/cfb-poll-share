"""Tests for the games sync, kickoff changes and feed flags."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import Classification, Game, KickoffChange, SeasonType, TeamSeason
from stats.services.sync_games import (
    parse_games,
    parse_start_date,
    sync_games,
)
from stats.services.sync_registry import GAMES, TEAMS, SyncContext, SyncResult, registry
from stats.signals import kickoff_changed
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

KICKOFF = datetime(2025, 8, 30, 19, 30, tzinfo=UTC)


class FakeClient:
    """Answers ``/games`` requests per season type and records the calls."""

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
def fbs_teams() -> None:
    """Store the four FBS teams in ``games_example`` for 2025."""
    season = SeasonFactory.create(year=2025)
    for cfbd_id in (1001, 1002, 1003, 1004):
        TeamSeasonFactory.create(
            team=TeamFactory.create(cfbd_id=cfbd_id), season=season
        )


@pytest.fixture
def regular(cfbd_fixture: Callable[[str], JSONValue]) -> list[JSONValue]:
    """Return the two ``games_example`` rows as a mutable list."""
    body = cfbd_fixture("games_example")
    assert isinstance(body, list)
    return body


def _run(client: FakeClient, season: int = 2025, week: int | None = None) -> SyncResult:
    """Run the sync once."""
    context = SyncContext(
        run=SyncRunFactory.create(season=season),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=season,
        week=week,
    )
    return sync_games(context)


def _row(body: list[JSONValue], index: int) -> dict[str, JSONValue]:
    """Return row ``index`` of a fixture body as a dict."""
    row = body[index]
    assert isinstance(row, dict)
    return row


def test_registered_after_teams() -> None:
    """The games resource depends on teams so memberships exist first."""
    spec = registry.get(GAMES)
    assert spec.sync is sync_games
    assert spec.depends_on == (TEAMS,)
    assert registry.names().index(TEAMS) < registry.names().index(GAMES)


def test_full_season_makes_two_calls_and_stores_utc_games(
    regular: list[JSONValue],
) -> None:
    """A full season asks for regular and postseason and stores aware UTC times."""
    client = FakeClient({"regular": regular})
    result = _run(client)
    assert [c[1] for c in client.calls] == [
        {"year": 2025, "seasonType": "regular"},
        {"year": 2025, "seasonType": "postseason"},
    ]
    assert result.rows_upserted == 2
    assert result.weeks == {1}
    game = Game.objects.get(cfbd_id=401752677)
    assert game.start_date == KICKOFF
    assert game.start_date is not None
    assert game.start_date.utcoffset() is not None
    assert game.season_id == 2025
    assert (game.week, game.season_type) == (1, SeasonType.REGULAR)
    assert (game.home_points, game.away_points, game.completed) == (31, 17, True)
    assert game.home_team_season.team.cfbd_id == 1001
    other = Game.objects.get(cfbd_id=401752678)
    assert (other.neutral_site, other.conference_game, other.completed) == (
        True,
        True,
        False,
    )
    assert other.home_points is None


def test_week_run_makes_one_regular_season_call(regular: list[JSONValue]) -> None:
    """Narrowing to a week asks only for that week of the regular season."""
    client = FakeClient({"regular": regular})
    _run(client, week=1)
    assert [c[1] for c in client.calls] == [
        {"year": 2025, "seasonType": "regular", "week": 1}
    ]


def test_resync_of_unchanged_feed_writes_nothing(regular: list[JSONValue]) -> None:
    """Re-running on an unchanged feed writes no rows and no kickoff changes."""
    client = FakeClient({"regular": regular})
    _run(client)
    with CaptureQueriesContext(connection) as queries:
        result = _run(client)
    assert result == SyncResult()
    assert KickoffChange.objects.count() == 0
    writes = [q["sql"] for q in queries if q["sql"].startswith(("INSERT", "UPDATE"))]
    # Only the SyncRun-free test setup row; no Game writes.
    assert not [sql for sql in writes if "stats_game" in sql]


def test_changed_kickoff_is_logged_and_announced(
    regular: list[JSONValue],
    django_capture_on_commit_callbacks: Callable[
        ..., AbstractContextManager[list[Callable[[], None]]]
    ],
) -> None:
    """A moved kickoff writes a KickoffChange and sends ``kickoff_changed``."""
    client = FakeClient({"regular": regular})
    _run(client)
    received: list[KickoffChange] = []

    def receiver(sender: object, *, change: KickoffChange, **kwargs: object) -> None:
        """Collect the change sent with the signal."""
        received.append(change)

    kickoff_changed.connect(receiver)
    try:
        _row(regular, 1)["startDate"] = "2025-08-30T20:00:00.000Z"
        with django_capture_on_commit_callbacks(execute=True):
            with_commit = _run(client)
    finally:
        kickoff_changed.disconnect(receiver)
    change = KickoffChange.objects.get()
    assert change.game.cfbd_id == 401752678
    assert change.previous_start_date == datetime(2025, 8, 30, 23, 0, tzinfo=UTC)
    assert change.new_start_date == datetime(2025, 8, 30, 20, 0, tzinfo=UTC)
    assert change.sync_run is not None
    assert [c.pk for c in received] == [change.pk]
    assert with_commit.weeks == {1}
    assert Game.objects.get(cfbd_id=401752678).start_date == datetime(
        2025, 8, 30, 20, 0, tzinfo=UTC
    )


def test_tbd_flag_change_is_a_kickoff_change(regular: list[JSONValue]) -> None:
    """A time becoming known (TBD to not TBD) is recorded, even at the same instant."""
    _row(regular, 1)["startTimeTBD"] = True
    client = FakeClient({"regular": regular})
    _run(client)
    _row(regular, 1)["startTimeTBD"] = False
    _run(client)
    change = KickoffChange.objects.get()
    assert (change.previous_start_time_tbd, change.new_start_time_tbd) == (True, False)


def test_score_change_alone_is_not_a_kickoff_change(regular: list[JSONValue]) -> None:
    """Finishing a game updates it without logging a kickoff change."""
    client = FakeClient({"regular": regular})
    _run(client)
    row = _row(regular, 1)
    row.update({"completed": True, "homePoints": 10, "awayPoints": 7})
    _run(client)
    assert KickoffChange.objects.count() == 0
    game = Game.objects.get(cfbd_id=401752678)
    assert (game.completed, game.home_points, game.away_points) == (True, 10, 7)


def test_lower_division_opponents_get_team_seasons(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """FCS and Division III opponents are linked, not dropped."""
    client = FakeClient({"regular": cfbd_fixture("games_divisions")})
    _run(client)
    assert Game.objects.count() == 2
    fcs = TeamSeason.objects.get(team__cfbd_id=2001, season_id=2025)
    small = TeamSeason.objects.get(team__cfbd_id=3001, season_id=2025)
    assert fcs.classification == Classification.FCS
    assert small.classification == Classification.OTHER
    assert Game.objects.get(cfbd_id=401752700).away_team_season == fcs
    assert Game.objects.get(cfbd_id=401752701).away_team_season == small


def test_existing_team_season_is_not_overwritten(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """A team the teams sync already stored keeps its row and classification."""
    stored = TeamSeasonFactory.create(
        team=TeamFactory.create(cfbd_id=2001, school="Small Valley State"),
        season_id=2025,
        classification=Classification.FBS,
    )
    _run(FakeClient({"regular": cfbd_fixture("games_divisions")}))
    stored.refresh_from_db()
    assert stored.classification == Classification.FBS
    assert stored.team.school == "Small Valley State"


def test_malformed_rows_are_skipped_and_dates_parsed(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """The row with no id is dropped; a TBD flag and offset-less time are kept."""
    records = parse_games(cfbd_fixture("games_divisions"), SeasonType.REGULAR)
    assert [r.cfbd_id for r in records] == [401752700, 401752701]
    assert records[0].start_time_tbd is True
    assert records[1].start_date == datetime(2025, 9, 6, 23, 0, tzinfo=UTC)
    assert [r.cancelled for r in records] == [False, True]


def test_finished_game_with_no_scores_is_flagged_cancelled(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """``/games`` has no ``status``; an unplayed game arrives finished, unscored.

    Regression for E5-20/E5-22: the old rule read a ``status`` that real rows
    never carry, so ``cancelled`` was never set.
    """
    _run(FakeClient({"regular": cfbd_fixture("games_divisions")}))
    assert Game.objects.get(cfbd_id=401752701).cancelled is True
    assert Game.objects.get(cfbd_id=401752700).cancelled is False


@pytest.mark.parametrize(
    ("completed", "home", "away", "cancelled"),
    [
        (True, None, None, True),
        (True, None, 62, False),  # one side only: a forfeit, not a cancellation
        (True, 0, 0, False),  # a real scoreless tie is a result
        (True, 31, 17, False),
        (False, None, None, False),  # not played yet
    ],
)
def test_cancelled_rule(
    regular: list[JSONValue],
    completed: bool,
    home: int | None,
    away: int | None,
    cancelled: bool,
) -> None:
    """Only a finished game with no score on either side is cancelled."""
    row = _row(regular, 0)
    row |= {"completed": completed, "homePoints": home, "awayPoints": away}
    records = parse_games([row], SeasonType.REGULAR)
    assert records[0].cancelled is cancelled


def test_a_status_field_is_ignored(regular: list[JSONValue]) -> None:
    """CFBD sends no ``status``; one that appears does not set ``cancelled``."""
    row = _row(regular, 1)
    row["status"] = "canceled"
    assert parse_games([row], SeasonType.REGULAR)[0].cancelled is False


def test_resync_corrects_a_game_stored_as_not_cancelled(
    regular: list[JSONValue],
) -> None:
    """A game stored before this rule is updated on the next sync."""
    client = FakeClient({"regular": list(regular)})
    _run(client)
    row = _row(regular, 1)
    row |= {"completed": True, "homePoints": None, "awayPoints": None}
    client.bodies["regular"] = [regular[0], row]
    _run(client)
    assert Game.objects.get(cfbd_id=401752678).cancelled is True


def test_game_missing_from_feed_is_flagged_then_cleared(
    regular: list[JSONValue],
) -> None:
    """A scheduled game that drops out is flagged, and unflagged when it returns."""
    client = FakeClient({"regular": list(regular)})
    _run(client)
    dropped = regular[1]
    client.bodies["regular"] = [regular[0]]
    result = _run(client)
    game = Game.objects.get(cfbd_id=401752678)
    assert game.missing_from_feed is True
    assert Game.objects.get(cfbd_id=401752677).missing_from_feed is False
    assert result.weeks == {1}
    client.bodies["regular"] = [regular[0], dropped]
    _run(client)
    game.refresh_from_db()
    assert game.missing_from_feed is False


def test_completed_game_missing_from_feed_is_not_flagged(
    regular: list[JSONValue],
) -> None:
    """Finished games are history, so dropping out of the feed is not flagged."""
    client = FakeClient({"regular": list(regular)})
    _run(client)
    client.bodies["regular"] = [regular[1]]
    _run(client)
    assert Game.objects.get(cfbd_id=401752677).missing_from_feed is False


def test_empty_feed_flags_nothing(regular: list[JSONValue]) -> None:
    """An empty response is treated as a CFBD problem, not a cleared schedule."""
    client = FakeClient({"regular": list(regular)})
    _run(client)
    client.bodies["regular"] = []
    _run(client)
    assert not Game.objects.filter(missing_from_feed=True).exists()


def test_week_run_only_flags_that_week(regular: list[JSONValue]) -> None:
    """A week-narrowed run never flags games from other weeks."""
    client = FakeClient({"regular": list(regular)})
    _run(client)
    later = Game.objects.get(cfbd_id=401752678)
    Game.objects.filter(pk=later.pk).update(week=5)
    client.bodies["regular"] = [regular[0]]
    _run(client, week=1)
    later.refresh_from_db()
    assert later.missing_from_feed is False


def test_postseason_games_do_not_flag_regular_season_games(
    regular: list[JSONValue],
) -> None:
    """Each season type is checked against its own feed only."""
    client = FakeClient({"regular": list(regular), "postseason": [regular[0]]})
    _run(client)
    assert not Game.objects.filter(missing_from_feed=True).exists()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2025-08-30T19:30:00.000Z", KICKOFF),
        ("2025-08-30T15:30:00-04:00", KICKOFF),
        ("2025-08-30T19:30:00", KICKOFF),
        ("not a date", None),
        ("", None),
        (None, None),
        (5, None),
    ],
)
def test_parse_start_date(value: JSONValue, expected: datetime | None) -> None:
    """Dates become aware UTC datetimes; anything unusable becomes None."""
    assert parse_start_date(value) == expected


def test_non_list_payload_stores_nothing() -> None:
    """A body that is not a list is logged and ignored."""
    assert parse_games({"error": "x"}, SeasonType.REGULAR) == []


def _lower_division_game(
    game_id: int, home: str | None, away: str | None
) -> dict[str, JSONValue]:
    """Return a ``/games`` row between two teams of the given classifications."""
    return {
        "id": game_id,
        "season": 2025,
        "week": 1,
        "seasonType": "regular",
        "startDate": "2025-08-30T19:30:00.000Z",
        "completed": False,
        "homeId": 5000 + game_id % 1000,
        "homeTeam": f"Home {game_id}",
        "homeClassification": home,
        "awayId": 6000 + game_id % 1000,
        "awayTeam": f"Away {game_id}",
        "awayClassification": away,
    }


def test_games_without_a_division_one_team_are_not_stored(
    regular: list[JSONValue],
) -> None:
    """Division II or III against each other, or unclassified, is dropped.

    Josh's rule (E5-23): store only games with an FBS or FCS team. The real
    2025 feed held 3,745 regular-season games, many with no Division I side.
    """
    body = [
        *regular,
        _lower_division_game(7001, "ii", "ii"),
        _lower_division_game(7002, "iii", None),
        _lower_division_game(7003, None, None),
    ]
    _run(FakeClient({"regular": body}))
    assert set(Game.objects.values_list("cfbd_id", flat=True)) == {401752677, 401752678}
    assert not TeamSeason.objects.filter(team__school__startswith="Home 70").exists()


@pytest.mark.parametrize(
    ("home", "away"), [("fcs", "ii"), ("iii", "fbs"), ("fbs", None), (None, "fcs")]
)
def test_a_game_with_one_division_one_team_is_stored(
    home: str | None, away: str | None
) -> None:
    """A single FBS or FCS side is enough, whatever the opponent is."""
    _run(FakeClient({"regular": [_lower_division_game(7010, home, away)]}))
    assert Game.objects.filter(cfbd_id=7010).exists()


def test_skipped_games_still_count_as_in_the_feed() -> None:
    """A game stored before this rule, still in the feed, is not flagged missing.

    Games the rule skips are in the feed, so the missing check must see them;
    otherwise every old lower-division row would be flagged on the next sync.
    """
    old = GameFactory.create(
        cfbd_id=7020, season__year=2025, week=1, season_type=SeasonType.REGULAR
    )
    other = GameFactory.create(
        cfbd_id=7021, season__year=2025, week=1, season_type=SeasonType.REGULAR
    )
    body: list[JSONValue] = [_lower_division_game(7020, "ii", "ii")]
    _run(FakeClient({"regular": body}))
    old.refresh_from_db()
    other.refresh_from_db()
    assert old.missing_from_feed is False
    assert other.missing_from_feed is True


def _new_team_queries(first_id: int, games: int) -> int:
    """Return the queries to sync ``games`` games between teams not yet stored."""
    body: list[JSONValue] = [
        _lower_division_game(first_id + n, "fbs", "fcs") for n in range(games)
    ]
    with CaptureQueriesContext(connection) as queries:
        _run(FakeClient({"regular": body}), week=1)
    assert Game.objects.filter(cfbd_id__gte=first_id).count() == games
    return len(queries)


def test_queries_do_not_grow_with_new_teams() -> None:
    """Creating teams and their seasons costs the same for two or twelve (#888)."""
    SeasonFactory.create(year=2025)
    # The first run also pays for one-off lookups, so it is not compared.
    _new_team_queries(7100, 1)
    assert _new_team_queries(7200, 1) == _new_team_queries(7300, 6)


def test_a_stored_team_without_a_team_season_keeps_its_name(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """Only the missing season row is added; the team is not renamed."""
    team = TeamFactory.create(cfbd_id=2001, school="Stored Name")
    _run(FakeClient({"regular": cfbd_fixture("games_divisions")}))
    team.refresh_from_db()
    assert team.school == "Stored Name"
    assert TeamSeason.objects.filter(team=team, season_id=2025).exists()
