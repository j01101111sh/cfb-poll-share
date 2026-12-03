"""Tests for the frozen-clock helpers."""

from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from django.utils import timezone

from core.tests.support.clock import DEFAULT_FROZEN_AT, frozen_clock


def test_frozen_clock_stops_time() -> None:
    """Inside the block, ``timezone.now()`` returns the frozen instant every time."""
    at = datetime(2026, 11, 28, 17, 0, tzinfo=UTC)
    with frozen_clock(at):
        assert timezone.now() == at
        assert timezone.now() == at


def test_frozen_clock_moves_on_request() -> None:
    """The traveller steps the clock past a kickoff."""
    with frozen_clock() as traveller:
        traveller.shift(timedelta(hours=3))
        assert timezone.now() == DEFAULT_FROZEN_AT + timedelta(hours=3)


def test_frozen_clock_refuses_naive_datetimes() -> None:
    """A naive datetime is rejected, because all datetimes are aware UTC."""
    with (
        pytest.raises(ValueError, match="aware"),
        frozen_clock(datetime(2026, 9, 5, 12, 0)),  # naive on purpose
    ):
        pass  # pragma: no cover


def test_default_frozen_instant_is_aware_utc() -> None:
    """The default instant is aware and in UTC."""
    assert DEFAULT_FROZEN_AT.tzinfo is UTC


def test_frozen_now_fixture(frozen_now: datetime) -> None:
    """``frozen_now`` freezes the clock and yields the frozen instant."""
    assert timezone.now() == frozen_now == DEFAULT_FROZEN_AT


def test_clock_fixture(clock: time_machine.Traveller) -> None:
    """``clock`` freezes the clock and can move it to a later instant."""
    later = DEFAULT_FROZEN_AT + timedelta(days=7)
    clock.move_to(later)
    assert timezone.now() == later
