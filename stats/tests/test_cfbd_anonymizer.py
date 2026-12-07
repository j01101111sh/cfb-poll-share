"""Tests for the CFBD fixture anonymizer and the committed synthetic recordings."""

import json
import logging
from io import StringIO
from pathlib import Path
from types import TracebackType
from typing import Self

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.tests.support.cfbd_fixtures import (
    CFBD_FIXTURES_DIR,
    JSONValue,
    load_cfbd_fixture,
)
from stats.models import SeasonType
from stats.services import cfbd_recording, sync_games, sync_lines
from stats.services.cfbd_anonymizer import (
    MARKER,
    AnonymizationLeakError,
    Anonymizer,
    kind_of,
)

type Rows = list[dict[str, JSONValue]]


def _rows(value: JSONValue) -> Rows:
    """Return ``value`` as a list of objects."""
    assert isinstance(value, list)
    return [item for item in value if isinstance(item, dict)]


def _game(**overrides: JSONValue) -> dict[str, JSONValue]:
    """Return a real-looking ``/games`` row."""
    row: dict[str, JSONValue] = {
        "id": 401000001,
        "season": 2025,
        "week": 3,
        "seasonType": "regular",
        "startDate": "2025-09-13T19:30:00.000Z",
        "completed": True,
        "venueId": 11,
        "venue": "Real Stadium",
        "homeId": 11,
        "homeTeam": "Real State",
        "homeClassification": "fbs",
        "homeConference": "Real Conference",
        "homePoints": 31,
        "homeLineScores": [7, 10, 7, 7],
        "awayId": 12,
        "awayTeam": "Other Tech",
        "awayClassification": "fcs",
        "awayConference": "Other Conference",
        "awayPoints": 17,
        "awayLineScores": [3, 7, 0, 7],
        "notes": None,
    }
    row.update(overrides)
    return row


def test_kind_of_reads_the_endpoint_from_the_fixture_name() -> None:
    """Longer prefixes win, and an unknown name is ``other``."""
    assert kind_of("games_teams_2025_week1") == "games_teams"
    assert kind_of("games_2025_regular") == "games"
    assert kind_of("stats_season_advanced") == "stats_season_advanced"
    assert kind_of("stats_season") == "stats_season"
    assert kind_of("mystery") == "other"


def test_the_same_input_always_gives_the_same_output() -> None:
    """Two instances with one seed agree; another seed does not."""
    body: JSONValue = [_game()]
    first = Anonymizer().anonymize("games_2025_regular", body)
    assert Anonymizer().anonymize("games_2025_regular", body) == first
    assert Anonymizer("another seed").anonymize("games_2025_regular", body) != first


def test_names_and_ids_are_replaced_and_stay_consistent_across_files() -> None:
    """A team keeps one invented name and id in every file."""
    anon = Anonymizer()
    games = _rows(anon.anonymize("games_2025_regular", [_game()]))
    lines = _rows(
        anon.anonymize(
            "lines_2025_regular",
            [
                {
                    "id": 401000001,
                    "homeTeamId": 11,
                    "homeTeam": "Real State",
                    "awayTeamId": 12,
                    "awayTeam": "Other Tech",
                    "lines": [],
                }
            ],
        )
    )
    game, line = games[0], lines[0]
    assert game["homeTeam"] != "Real State"
    assert (game["homeTeam"], game["homeId"]) == (line["homeTeam"], line["homeTeamId"])
    assert game["id"] == line["id"] != 401000001
    assert game["venue"] != "Real Stadium"
    assert game["homeConference"] != "Real Conference"


def test_scores_add_up_and_agree_across_files() -> None:
    """Line scores sum to the invented points, which match the box score."""
    anon = Anonymizer()
    game = _rows(anon.anonymize("games_2025_regular", [_game()]))[0]
    for side in ("home", "away"):
        scores = game[f"{side}LineScores"]
        assert isinstance(scores, list)
        assert sum(q for q in scores if isinstance(q, int)) == game[f"{side}Points"]
        assert all(isinstance(q, int) and q >= 0 for q in scores)
    box = _rows(
        anon.anonymize(
            "games_teams_2025_week1",
            [
                {
                    "id": 401000001,
                    "teams": [
                        {"team": "Real State", "homeAway": "home", "points": 31},
                        {"team": "Other Tech", "homeAway": "away", "points": 17},
                    ],
                }
            ],
        )
    )[0]
    teams = box["teams"]
    assert isinstance(teams, list)
    assert [t["points"] for t in teams if isinstance(t, dict)] == [
        game["homePoints"],
        game["awayPoints"],
    ]


def test_missing_scores_stay_missing() -> None:
    """A finished game with no points is the edge case worth keeping."""
    row = _game(homePoints=None, awayPoints=None, homeLineScores=None)
    out = _rows(Anonymizer().anonymize("games_2025_regular", [row]))[0]
    assert out["homePoints"] is None
    assert out["awayPoints"] is None
    assert out["homeLineScores"] is None


def test_spread_keeps_its_sign_and_matches_its_text() -> None:
    """The home-perspective spread still agrees with ``formattedSpread``."""
    row: dict[str, JSONValue] = {
        "id": 5,
        "homeTeamId": 1,
        "homeTeam": "Real State",
        "awayTeamId": 2,
        "awayTeam": "Other Tech",
        "lines": [
            {"provider": "A", "spread": -7.5, "formattedSpread": "Real State -7.5"},
            {"provider": "B", "spread": 3, "formattedSpread": "Other Tech -3"},
            {"provider": "C", "spread": None, "formattedSpread": ""},
            {"provider": "D", "spread": 0, "formattedSpread": "EVEN"},
        ],
    }
    out = _rows(Anonymizer().anonymize("lines_2025_regular", [row]))[0]
    lines = _rows(out["lines"])
    assert lines[0]["spread"] < 0  # ty: ignore[unsupported-operator]  # a number: it was one going in
    assert lines[1]["spread"] > 0  # ty: ignore[unsupported-operator]  # a number: it was one going in
    assert lines[2]["spread"] is None
    assert lines[2]["formattedSpread"] == ""
    assert lines[3]["spread"] == 0
    parsed = sync_lines.parse_lines([out])
    assert len(parsed) == len(lines)  # one record per provider line
    for line in lines[:2]:
        spread = line["spread"]
        assert isinstance(spread, int | float)
        assert sync_lines.spread_matches(
            sync_lines.Decimal(str(spread)),
            str(line["formattedSpread"]),
            str(out["homeTeam"]),
            str(out["awayTeam"]),
        )


def test_poll_ranks_stay_in_order_and_points_never_rise() -> None:
    """Ranks are kept and a worse rank never has more points."""
    ranks: list[JSONValue] = [
        {
            "rank": i + 1,
            "teamId": i,
            "school": f"S{i}",
            "conference": "C",
            "firstPlaceVotes": 0,
            "points": 1500 - i * 3,
        }
        for i in range(25)
    ]
    body: JSONValue = [
        {
            "season": 2025,
            "seasonType": "regular",
            "week": 1,
            "polls": [{"poll": "AP Top 25", "isFinal": None, "ranks": ranks}],
        }
    ]
    out = _rows(Anonymizer().anonymize("rankings_2025", body))[0]
    polls = _rows(out["polls"])
    assert polls[0]["poll"] == "AP Top 25"
    got = _rows(polls[0]["ranks"])
    assert [r["rank"] for r in got] == list(range(1, 26))
    points = [r["points"] for r in got]
    assert all(isinstance(p, int) for p in points)
    whole = [p for p in points if isinstance(p, int)]
    assert whole == sorted(whole, reverse=True)


def test_rates_stay_between_zero_and_one_and_types_are_kept() -> None:
    """A success rate stays a rate; ints stay ints; the typo key survives."""
    row: dict[str, JSONValue] = {
        "season": 2025,
        "team": "Real State",
        "conference": "Real Conference",
        "offense": {"successRate": 0.99, "plays": 800, "totalOpportunies": 70},
    }
    out = _rows(Anonymizer().anonymize("stats_season_advanced", [row]))[0]
    offense = out["offense"]
    assert isinstance(offense, dict)
    assert 0.0 <= offense["successRate"] <= 1.0  # ty: ignore[unsupported-operator]  # a float: it was one going in
    assert isinstance(offense["plays"], int)
    assert "totalOpportunies" in offense
    assert offense["plays"] != 800 or offense["successRate"] != 0.99


def test_box_score_strings_keep_their_format() -> None:
    """Pairs, times and decimals keep their pattern; totals add up."""
    stats = [
        ("completionAttempts", "16-21"),
        ("possessionTime", "35:33"),
        ("yardsPerPass", "13.2"),
        ("rushingYards", "201"),
        ("netPassingYards", "278"),
        ("totalYards", "479"),
    ]
    body: JSONValue = [
        {
            "id": 9,
            "teams": [
                {
                    "teamId": 1,
                    "team": "Real State",
                    "homeAway": "home",
                    "points": 3,
                    "stats": [{"category": c, "stat": v} for c, v in stats],
                }
            ],
        }
    ]
    out = _rows(Anonymizer().anonymize("games_teams_2025_week1", body))[0]
    team = _rows(out["teams"])[0]
    got = {str(s["category"]): str(s["stat"]) for s in _rows(team["stats"])}
    made, tried = (int(n) for n in got["completionAttempts"].split("-"))
    assert made <= tried
    _minutes, seconds = got["possessionTime"].split(":")
    assert 0 <= int(seconds) < 60
    assert len(got["yardsPerPass"].split(".")[1]) == 1
    assert int(got["totalYards"]) == int(got["rushingYards"]) + int(
        got["netPassingYards"]
    )


def test_players_are_renamed_from_their_id() -> None:
    """The same real player gets one invented id and name in every file."""
    anon = Anonymizer()
    stat = _rows(
        anon.anonymize(
            "stats_player_season",
            [
                {
                    "season": 2025,
                    "playerId": "77",
                    "player": "Real Person",
                    "team": "Real State",
                    "conference": "C",
                    "category": "passing",
                    "statType": "YDS",
                    "position": "QB",
                    "stat": "1,234",
                }
            ],
        )
    )[0]
    roster = _rows(
        anon.anonymize(
            "roster",
            [
                {
                    "id": "77",
                    "firstName": "Real",
                    "lastName": "Person",
                    "team": "Real State",
                    "year": 2,
                    "jersey": 7,
                    "height": 74,
                    "weight": 210,
                    "recruitIds": ["5"],
                }
            ],
        )
    )[0]
    assert stat["playerId"] == roster["id"] != "77"
    assert stat["player"] == f"{roster['firstName']} {roster['lastName']}"
    assert stat["player"] != "Real Person"
    assert "," in str(stat["stat"])  # thousands separator kept
    assert roster["year"] == 2  # class year is vocabulary


def test_unknown_fields_are_hashed_not_copied(caplog: pytest.LogCaptureFixture) -> None:
    """A field with no rule fails safe: its string is replaced and a warning logged."""
    with caplog.at_level(logging.WARNING):
        out = _rows(
            Anonymizer().anonymize("games_2025_regular", [{"newField": "secret"}])
        )[0]
    assert out["newField"] != "secret"
    assert str(out["newField"]).startswith("anon-")
    assert "newField" in caplog.text


def test_info_is_left_alone() -> None:
    """``/info`` holds quota figures and no records."""
    body: JSONValue = {"monthlyLimit": 1000, "usedCalls": 3, "tierName": "Free"}
    assert Anonymizer().anonymize("info", body) == body


def test_the_leak_check_catches_a_real_name_left_behind() -> None:
    """A real team name in the output, even inside text, is an error."""
    anon = Anonymizer()
    anon.anonymize("games_2025_regular", [_game()])
    with pytest.raises(AnonymizationLeakError, match="Real State"):
        anon.assert_no_leaks("x", {"notes": "Game at Real State on Saturday"})
    with pytest.raises(AnonymizationLeakError):
        anon.assert_no_leaks("x", ["Other Tech"])
    anon.assert_no_leaks("x", [{"notes": "nothing real here"}])


def test_survey_values_are_kept_only_for_vocabulary_fields() -> None:
    """Short value lists of figures and names are dropped from the manifest."""
    survey = {
        "classification": {"count": 2, "values": ["fbs", "fcs"]},
        "defense.havoc.db": {"count": 2, "values": ["0.1", "0.2"]},
        "teams[].conference": {"count": 2, "values": ["Real Conference"]},
    }
    clean = Anonymizer().sanitize_survey(survey)
    assert clean["classification"]["values"] == ["fbs", "fcs"]
    assert "values" not in clean["defense.havoc.db"]
    assert "values" not in clean["teams[].conference"]


class _RealSource:
    """A ``ResponseSource`` answering every list request with one real-looking game."""

    def __enter__(self) -> Self:
        """Return self."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Nothing to release."""

    def get(self, endpoint: str, params: object = None) -> JSONValue:
        """Return a real-looking body."""
        if endpoint == "/info":
            return {"monthlyLimit": 1000}
        return [_game()]


def test_the_recorder_never_writes_the_real_body(tmp_path: Path) -> None:
    """Fixtures hold invented values and the manifest is marked and value-free."""
    cfbd_recording.record_all(
        _RealSource(), 2025, tmp_path, only=frozenset({"games_2025_regular"})
    )
    text = (tmp_path / "games_2025_regular.json").read_text()
    assert "Real State" not in text
    assert "401000001" not in text
    manifest = json.loads((tmp_path / cfbd_recording.MANIFEST_NAME).read_text())
    assert manifest[MARKER] is True
    fields = manifest["files"]["games_2025_regular"]["fields"]
    assert "values" not in fields["homeTeam"]
    assert fields["homeClassification"]["values"] == ["fbs"]


def _plain_folder(tmp_path: Path) -> Path:
    """Write a tiny raw recording and its manifest; return the folder."""
    (tmp_path / "games_2025_regular.json").write_text(json.dumps([_game()]))
    (tmp_path / "hand_written_example.json").write_text('[{"homeTeam": "Mine"}]')
    manifest = {
        "season": 2025,
        "files": {
            "games_2025_regular": {
                "endpoint": "/games",
                "params": {},
                "fields": {"homeTeam": {"count": 1, "values": ["Real State"]}},
            }
        },
    }
    (tmp_path / cfbd_recording.MANIFEST_NAME).write_text(json.dumps(manifest))
    return tmp_path


def test_anonymize_directory_rewrites_listed_files_once(tmp_path: Path) -> None:
    """Listed files change, other files stay, and a second pass is refused."""
    folder = _plain_folder(tmp_path)
    out = StringIO()
    call_command("anonymize_cfbd_fixtures", directory=folder, stdout=out)
    assert "Anonymized 1 files" in out.getvalue()
    assert "Real State" not in (folder / "games_2025_regular.json").read_text()
    assert "Mine" in (folder / "hand_written_example.json").read_text()
    manifest = json.loads((folder / cfbd_recording.MANIFEST_NAME).read_text())
    assert manifest[MARKER] is True
    assert "values" not in manifest["files"]["games_2025_regular"]["fields"]["homeTeam"]
    with pytest.raises(CommandError, match="already anonymized"):
        call_command("anonymize_cfbd_fixtures", directory=folder)


def test_anonymize_command_needs_a_manifest(tmp_path: Path) -> None:
    """An empty folder is an error, not a silent success."""
    with pytest.raises(CommandError, match="No manifest"):
        call_command("anonymize_cfbd_fixtures", directory=tmp_path)


# -- the committed recordings ------------------------------------------------


def _committed(name: str) -> JSONValue:
    """Load one committed recording."""
    return load_cfbd_fixture(name)


def test_committed_manifest_says_the_recordings_are_synthetic() -> None:
    """The marker is what stops anyone anonymizing the same folder twice."""
    manifest = json.loads(
        (CFBD_FIXTURES_DIR / cfbd_recording.MANIFEST_NAME).read_text("utf-8")
    )
    assert manifest[MARKER] is True


def test_committed_recordings_hold_no_cfbd_ids_or_urls() -> None:
    """Ids are in the invented ranges and no CFBD host or real-looking id remains."""
    for path in CFBD_FIXTURES_DIR.glob("*.json"):
        assert "collegefootballdata.com" not in path.read_text("utf-8"), path.name
    for game in _rows(_committed("games_2025_regular")) + _rows(
        _committed("games_2025_postseason")
    ):
        assert isinstance(game["id"], int)
        assert game["id"] >= 800_000_000
        assert isinstance(game["homeId"], int)
        assert game["homeId"] >= 100_000
    for team in _rows(_committed("teams")):
        assert isinstance(team["id"], int)
        assert team["id"] >= 100_000
        assert team["logos"] is None or all(
            str(u).startswith("https://example.invalid/") for u in _rows_or_strs(team)
        )


def _rows_or_strs(team: dict[str, JSONValue]) -> list[JSONValue]:
    """Return a team's logo list, or nothing."""
    logos = team["logos"]
    return logos if isinstance(logos, list) else []


def test_committed_games_still_have_scores_that_add_up() -> None:
    """Every recorded game with line scores sums to its points."""
    checked = 0
    for game in _rows(_committed("games_2025_regular")):
        for side in ("home", "away"):
            scores, points = game[f"{side}LineScores"], game[f"{side}Points"]
            if isinstance(scores, list) and scores and isinstance(points, int):
                assert sum(q for q in scores if isinstance(q, int)) == points
                checked += 1
    assert checked


def test_committed_games_parse() -> None:
    """The synthetic games still go through the real parser, none dropped."""
    body = _committed("games_2025_regular")
    assert len(sync_games.parse_games(body, SeasonType.REGULAR)) == len(_rows(body))
