"""Tests for loading recorded CFBD responses."""

from collections.abc import Callable

import pytest

from core.tests.support.cfbd_fixtures import (
    CFBD_FIXTURES_DIR,
    JSONValue,
    available_cfbd_fixtures,
    cfbd_fixture_path,
    load_cfbd_fixture,
)


def test_fixtures_folder_holds_at_least_one_recording() -> None:
    """The example recording is listed by name, without its suffix."""
    assert "games_example" in available_cfbd_fixtures()


def test_load_returns_parsed_json() -> None:
    """Loading a recording returns the decoded response body."""
    games = load_cfbd_fixture("games_example")
    assert isinstance(games, list)
    first = games[0]
    assert isinstance(first, dict)
    assert first["homeTeam"] == "Home State"
    assert first["startDate"] == "2025-08-30T19:30:00.000Z"


def test_fixture_is_available_through_pytest(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """The ``cfbd_fixture`` pytest fixture loads recordings by name."""
    assert cfbd_fixture("games_example") == load_cfbd_fixture("games_example")


def test_unknown_fixture_names_the_available_ones() -> None:
    """A missing recording raises and lists what does exist."""
    with pytest.raises(FileNotFoundError, match="games_example"):
        load_cfbd_fixture("no_such_recording")


@pytest.mark.parametrize("name", ["../fixtures/frontend_manifest", "/etc/passwd"])
def test_names_cannot_escape_the_fixtures_folder(name: str) -> None:
    """Path traversal out of the fixtures folder is refused."""
    with pytest.raises(ValueError, match="outside"):
        cfbd_fixture_path(name)


@pytest.mark.parametrize("name", available_cfbd_fixtures())
def test_every_recording_is_valid_json(name: str) -> None:
    """Each file in the fixtures folder parses as JSON."""
    assert (CFBD_FIXTURES_DIR / f"{name}.json").is_file()
    assert load_cfbd_fixture(name) is not None
