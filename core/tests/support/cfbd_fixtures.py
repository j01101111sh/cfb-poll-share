"""Load recorded CollegeFootballData (CFBD) API responses for tests.

Tests never call CFBD. Code that talks to the API is tested against JSON files
in ``core/tests/fixtures/cfbd/``, each holding the body of one API response.
See the README in that folder for how to add a recording.
"""

import json
import logging
from pathlib import Path
from typing import cast

logger = logging.getLogger(__name__)

type JSONValue = (
    dict[str, JSONValue] | list[JSONValue] | str | int | float | bool | None
)

CFBD_FIXTURES_DIR: Path = Path(__file__).resolve().parent.parent / "fixtures" / "cfbd"


def available_cfbd_fixtures() -> list[str]:
    """Return the names of every recorded CFBD response, without ``.json``."""
    return sorted(path.stem for path in CFBD_FIXTURES_DIR.glob("*.json"))


def cfbd_fixture_path(name: str) -> Path:
    """Return the file that holds the recorded response called ``name``.

    Args:
        name: The fixture's file name without the ``.json`` suffix,
            for example ``"games_example"``.

    Raises:
        ValueError: If ``name`` points outside the fixtures folder.
        FileNotFoundError: If no fixture has that name.
    """
    path = (CFBD_FIXTURES_DIR / f"{name}.json").resolve()
    if not path.is_relative_to(CFBD_FIXTURES_DIR):
        msg = f"CFBD fixture name {name!r} points outside {CFBD_FIXTURES_DIR}."
        raise ValueError(msg)
    if not path.is_file():
        known = ", ".join(available_cfbd_fixtures()) or "none"
        msg = f"No CFBD fixture named {name!r}. Available: {known}."
        raise FileNotFoundError(msg)
    return path


def load_cfbd_fixture(name: str) -> JSONValue:
    """Return the parsed JSON body of the recorded response called ``name``.

    Args:
        name: The fixture's file name without the ``.json`` suffix.
    """
    path = cfbd_fixture_path(name)
    logger.debug("Loading CFBD fixture %s", path.name)
    data: object = json.loads(path.read_text(encoding="utf-8"))
    # json.loads only ever produces values that fit JSONValue.
    return cast("JSONValue", data)
