"""Tests for bracket formats as data (E14-20)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from predictions.services.bracket_formats import (
    BracketFormat,
    BracketFormatError,
    UnknownFormatError,
    get_format,
    load_formats,
    parse_format,
    shipped_formats,
)


def _twelve() -> dict[str, Any]:
    """Return a copy of the shipped 12-team format as plain data."""
    return copy.deepcopy(get_format("cfp-12").to_dict())


def _twenty_four() -> dict[str, Any]:
    """Build a 24-team format as data, to show a new size needs no new code.

    Seeds 1 to 8 get byes. Round 1 is 9 v 24 through 16 v 17, round 2 pairs
    each bye seed with a round 1 winner, then quarterfinals, semifinals and the
    final fold the tree.
    """
    rounds = [
        {"number": n, "name": name, "points": points, "neutral_site": n > 2}
        for n, name, points in (
            (1, "First round", 10),
            (2, "Second round", 20),
            (3, "Quarterfinals", 40),
            (4, "Semifinals", 80),
            (5, "Championship", 160),
        )
    ]
    slots: list[dict[str, Any]] = []
    for low in range(9, 17):
        slots.append(
            {
                "id": f"r1-{low}",
                "round": 1,
                "sides": [{"seed": low}, {"seed": 25 - (low - 8)}],
            }
        )
    for bye in range(1, 9):
        slots.append(
            {
                "id": f"r2-{bye}",
                "round": 2,
                "sides": [{"seed": bye}, {"winner_of": f"r1-{17 - bye}"}],
            }
        )
    for index in range(4):
        slots.append(
            {
                "id": f"r3-{index}",
                "round": 3,
                "sides": [
                    {"winner_of": f"r2-{index + 1}"},
                    {"winner_of": f"r2-{8 - index}"},
                ],
            }
        )
    slots.append(
        {
            "id": "r4-a",
            "round": 4,
            "sides": [{"winner_of": "r3-0"}, {"winner_of": "r3-3"}],
        }
    )
    slots.append(
        {
            "id": "r4-b",
            "round": 4,
            "sides": [{"winner_of": "r3-1"}, {"winner_of": "r3-2"}],
        }
    )
    slots.append(
        {
            "id": "r5",
            "round": 5,
            "sides": [{"winner_of": "r4-a"}, {"winner_of": "r4-b"}],
        }
    )
    return {
        "slug": "cfp-24",
        "name": "24-team playoff",
        "team_count": 24,
        "rounds": rounds,
        "slots": slots,
    }


def test_the_twelve_team_format_ships() -> None:
    """The shipped file holds the 12-team format with four rounds and four byes."""
    fmt = get_format("cfp-12")
    assert [item.slug for item in shipped_formats()] == ["cfp-12"]
    assert fmt.team_count == 12
    assert len(fmt.slots) == 11
    assert fmt.byes == (1, 2, 3, 4)
    assert [item.points for item in fmt.rounds] == [10, 20, 40, 80]
    assert [item.neutral_site for item in fmt.rounds] == [False, True, True, True]


def test_the_first_round_pairings_and_the_tree() -> None:
    """5 v 12, 6 v 11, 7 v 10 and 8 v 9, with the 1 seed meeting the 8 v 9 winner."""
    fmt = get_format("cfp-12")
    first = {
        slot.id: sorted(side.seed or 0 for side in slot.sides)
        for slot in fmt.slots
        if slot.round == 1
    }
    assert first == {
        "r1-5v12": [5, 12],
        "r1-6v11": [6, 11],
        "r1-7v10": [7, 10],
        "r1-8v9": [8, 9],
    }
    assert fmt.slot("r2-1").sides[1].winner_of == "r1-8v9"
    assert fmt.slot("r3-top").sides[1].winner_of == "r2-4"


def test_a_twenty_four_team_format_is_only_data() -> None:
    """The same schema and checks accept a 24-team, five-round tree."""
    fmt = parse_format(_twenty_four())
    assert fmt.team_count == 24
    assert len(fmt.slots) == 23
    assert fmt.byes == tuple(range(1, 9))
    assert fmt.round(5).points == 160


def test_a_format_round_trips_through_its_stored_copy() -> None:
    """A bracket stores ``to_dict`` and reads it back to the same format."""
    fmt = get_format("cfp-12")
    assert parse_format(fmt.to_dict()) == fmt


def test_unknown_format_is_refused() -> None:
    """Looking up a missing slug raises."""
    with pytest.raises(UnknownFormatError):
        get_format("cfp-99")


def _mutate(change: str) -> dict[str, Any]:
    """Return the 12-team data with one thing broken."""
    data = _twelve()
    match change:
        case "slug":
            data["slug"] = "Bad Slug"
        case "count":
            data["team_count"] = 16
        case "seed_missing":
            data["slots"][0]["sides"][0] = {"seed": 6}
        case "unknown_feeder":
            data["slots"][4]["sides"][1] = {"winner_of": "nope"}
        case "later_feeder":
            data["slots"][4]["sides"][1] = {"winner_of": "r4-final"}
        case "double_feed":
            data["slots"][5]["sides"][1] = {"winner_of": "r1-8v9"}
        case "duplicate_id":
            data["slots"][1]["id"] = data["slots"][0]["id"]
        case "round_order":
            data["rounds"][1]["number"] = 3
        case "points":
            data["rounds"][0]["points"] = 0
        case "neutral":
            data["rounds"][0]["neutral_site"] = "no"
        case "sides":
            data["slots"][0]["sides"] = [{"seed": 5}]
        case "side_shape":
            data["slots"][0]["sides"][0] = {"seed": 5, "winner_of": "x"}
        case "slot_round":
            data["slots"][0]["round"] = 9
        case "no_rounds":
            data["rounds"] = []
        case "no_slots":
            data["slots"] = []
        case "name":
            data["name"] = " "
        case _:
            raise AssertionError(change)
    return data


@pytest.mark.parametrize(
    "change",
    [
        "slug",
        "count",
        "seed_missing",
        "unknown_feeder",
        "later_feeder",
        "double_feed",
        "duplicate_id",
        "round_order",
        "points",
        "neutral",
        "sides",
        "side_shape",
        "slot_round",
        "no_rounds",
        "no_slots",
        "name",
    ],
)
def test_malformed_formats_are_refused(change: str) -> None:
    """Every kind of bad definition raises a clear error."""
    with pytest.raises(BracketFormatError):
        parse_format(_mutate(change))


def test_a_format_must_be_an_object() -> None:
    """A list is not a format."""
    with pytest.raises(BracketFormatError):
        parse_format([])


def _write(tmp_path: Path, payload: object) -> Path:
    """Write ``payload`` as JSON and return the path."""
    path = tmp_path / "formats.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_load_formats_reads_a_file(tmp_path: Path) -> None:
    """A valid file loads, including two formats side by side."""
    path = _write(tmp_path, {"version": 1, "formats": [_twelve(), _twenty_four()]})
    loaded = load_formats(path)
    assert [item.slug for item in loaded] == ["cfp-12", "cfp-24"]
    assert all(isinstance(item, BracketFormat) for item in loaded)


@pytest.mark.parametrize(
    "payload",
    [
        {"version": 2, "formats": []},
        {"version": 1, "formats": []},
        {"version": 1},
        [],
    ],
)
def test_load_formats_refuses_a_bad_file(tmp_path: Path, payload: object) -> None:
    """A wrong version or an empty list is an error."""
    with pytest.raises(BracketFormatError):
        load_formats(_write(tmp_path, payload))


def test_load_formats_refuses_missing_and_broken_files(tmp_path: Path) -> None:
    """A missing file and invalid JSON are errors, not crashes."""
    with pytest.raises(BracketFormatError):
        load_formats(tmp_path / "missing.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(BracketFormatError):
        load_formats(broken)


def test_load_formats_refuses_a_repeated_slug(tmp_path: Path) -> None:
    """Two formats cannot share a slug."""
    path = _write(tmp_path, {"version": 1, "formats": [_twelve(), _twelve()]})
    with pytest.raises(BracketFormatError, match="Duplicate"):
        load_formats(path)
