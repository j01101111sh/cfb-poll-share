"""Tests for resolving the current season from a date."""

from datetime import UTC, date, datetime

import pytest
import time_machine

from stats.services.season import current_season


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 1, 1), 2025),  # New Year's Day, bowl season
        (date(2026, 1, 20), 2025),  # the national championship
        (date(2026, 3, 15), 2025),
        (date(2026, 7, 31), 2025),  # last day before the new season
        (date(2026, 8, 1), 2026),  # first day of the new season
        (date(2026, 8, 29), 2026),  # Week 0
        (date(2026, 12, 31), 2026),
        (date(2027, 1, 1), 2026),
    ],
)
def test_boundary_dates(today: date, expected: int) -> None:
    """January to July map to the previous year, August to December to this one."""
    assert current_season(today) == expected


def test_defaults_to_today_in_utc() -> None:
    """Without an argument the frozen UTC date decides."""
    with time_machine.travel(datetime(2027, 1, 9, 3, 0, tzinfo=UTC), tick=False):
        assert current_season() == 2026
    with time_machine.travel(datetime(2026, 8, 1, 0, 0, tzinfo=UTC), tick=False):
        assert current_season() == 2026
