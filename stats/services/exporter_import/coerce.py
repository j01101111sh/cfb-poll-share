"""Turn CSV cell text back into the JSON types the CFBD API returned."""

import json
import math
from typing import Final, cast

from stats.services.cfbd_types import JSONValue
from stats.services.exporter_import.datasets import normalize
from stats.services.exporter_import.reader import Row

# Type codes for ``shape``: i int, f float, b bool, s text, l JSON list.
type Fields = dict[str, str]


def to_int(text: str) -> int | None:
    """Return ``text`` as an int ("12" and "12.0"), or None when blank or not whole."""
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        number = to_float(text)
        if number is not None and number.is_integer():
            return int(number)
        return None


def to_float(text: str) -> float | None:
    """Return ``text`` as a finite float, or None when blank or not a number."""
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def to_number(text: str) -> int | float | None:
    """Return an int for whole-number text, a float for the rest, else None."""
    number = to_float(text)
    if number is None:
        return None
    return int(text) if text.lstrip("-").isdigit() else number


def to_bool(text: str) -> bool | None:
    """Return True/False for "true"/"false" (any case), else None."""
    lowered = text.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return None


def to_list(text: str) -> list[JSONValue] | None:
    """Return the JSON list in ``text`` (for example ``[ 0, 7 ]``), else None."""
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return cast("list[JSONValue]", value) if isinstance(value, list) else None


_CONVERTERS: Final = {
    "i": to_int,
    "f": to_float,
    "b": to_bool,
    "l": to_list,
}


def convert(text: str, code: str) -> JSONValue:
    """Convert ``text`` by type ``code``; blank cells become None."""
    if code == "s":
        return text or None
    return cast("JSONValue", _CONVERTERS[code](text))


def shape(row: Row, fields: Fields, *, prefix: str = "") -> dict[str, JSONValue]:
    """Build an API object from a row.

    ``fields`` maps the API's camelCase key to a type code. A column is found by
    its normalised name, with ``prefix`` in front (``Location Id`` for
    ``prefix="location"``). A missing column gives None, as a null field would.
    """
    return {
        key: convert(row.get(normalize(prefix + key), ""), code)
        for key, code in fields.items()
    }
