"""Tests for the time zone of log timestamps."""

import json
import logging

import pytest

from config.log_config import TEXT_FORMAT
from config.runtime_settings import RUNTIME_SETTINGS_BY_KEY
from core.log.formatters import JsonFormatter, TextFormatter

# 2026-01-15 12:00:00 and 2026-07-15 12:00:00 UTC, either side of daylight saving.
WINTER = 1768478400.0
SUMMER = 1784116800.0


def _record(created: float) -> logging.LogRecord:
    """Return a record stamped at ``created``."""
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "hi", None, None)
    record.created = created
    record.request_id = "-"
    return record


@pytest.mark.parametrize(
    ("created", "expected"),
    [
        (WINTER, "2026-01-15 07:00:00.000-05:00"),
        (SUMMER, "2026-07-15 08:00:00.000-04:00"),
    ],
)
def test_text_lines_are_stamped_in_the_zone(created: float, expected: str) -> None:
    """The offset follows daylight saving."""
    formatter = TextFormatter(TEXT_FORMAT, time_zone="America/New_York")
    assert formatter.format(_record(created)).startswith(f"{expected} INFO")


def test_json_lines_are_stamped_in_the_zone() -> None:
    """The JSON timestamp carries the zone's offset."""
    line = JsonFormatter(time_zone="America/Chicago").format(_record(WINTER))
    assert json.loads(line)["timestamp"] == "2026-01-15T06:00:00-06:00"


def test_bad_zone_name_is_rejected() -> None:
    """The setting accepts IANA names only."""
    setting = RUNTIME_SETTINGS_BY_KEY["SITE_TIME_ZONE"]
    assert setting.parse(" Europe/Paris ") == "Europe/Paris"
    for bad in ("Mars/Base", "../etc/passwd", "America"):
        with pytest.raises(ValueError, match="IANA"):
            setting.parse(bad)
