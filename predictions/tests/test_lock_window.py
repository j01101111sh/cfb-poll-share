"""Tests for the lock window rules."""

from datetime import UTC, datetime, timedelta

import pytest

from predictions.services.lock_window import (
    in_lock_window,
    lock_deadline,
    lock_opens_at,
)
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db

KICKOFF = datetime(2031, 9, 6, 19, 30, tzinfo=UTC)
LEAD = timedelta(minutes=60)


def test_deadline_is_the_kickoff() -> None:
    """A game with a kickoff time locks until that instant."""
    game = GameFactory.build(start_date=KICKOFF, start_time_tbd=False)
    assert lock_deadline(game) == KICKOFF
    assert lock_opens_at(game, LEAD) == KICKOFF - LEAD


def test_deadline_without_a_date_is_none() -> None:
    """A game with no date never opens a lock window."""
    game = GameFactory.build(start_date=None)
    assert lock_deadline(game) is None
    assert lock_opens_at(game, LEAD) is None
    assert not in_lock_window(game, KICKOFF, LEAD)


def test_tbd_deadline_is_the_start_of_the_utc_date() -> None:
    """A game with no kickoff time locks before the first instant of its date."""
    game = GameFactory.build(
        start_date=datetime(2031, 9, 6, 4, 0, tzinfo=UTC), start_time_tbd=True
    )
    assert lock_deadline(game) == datetime(2031, 9, 6, 0, 0, tzinfo=UTC)
    assert lock_opens_at(game, LEAD) == datetime(2031, 9, 5, 23, 0, tzinfo=UTC)


def test_window_is_open_from_the_lead_until_the_deadline() -> None:
    """The window includes its opening instant and excludes the deadline."""
    game: Game = GameFactory.build(start_date=KICKOFF, start_time_tbd=False)
    opens = KICKOFF - LEAD
    assert not in_lock_window(game, opens - timedelta(seconds=1), LEAD)
    assert in_lock_window(game, opens, LEAD)
    assert in_lock_window(game, KICKOFF - timedelta(seconds=1), LEAD)
    assert not in_lock_window(game, KICKOFF, LEAD)


def test_lead_defaults_to_the_runtime_setting() -> None:
    """Without an explicit lead the window uses LOCK_LEAD_MINUTES (60 by default)."""
    game = GameFactory.build(start_date=KICKOFF, start_time_tbd=False)
    assert lock_opens_at(game) == KICKOFF - LEAD
