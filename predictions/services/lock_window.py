"""When a game's lock window opens and closes.

A pick is locked by creating it, and it may only be created inside the game's
lock window: from ``LOCK_LEAD_MINUTES`` before the deadline until the deadline.
The deadline is the kickoff. A game whose start time is still to be decided
(``start_time_tbd``) has only a date, so its deadline is the start of that
date in UTC: the earliest the game could possibly kick off. That is
conservative (the pick is made earlier than strictly needed) and never lets a
pick see anything from after the real kickoff. See ADR 0007.
"""

from datetime import UTC, datetime, time, timedelta

from core.services import runtime_settings
from stats.models import Game


def lock_lead() -> timedelta:
    """Return how long before the deadline a game's lock window opens."""
    return timedelta(minutes=runtime_settings.get_int("LOCK_LEAD_MINUTES"))


def lock_deadline(game: Game) -> datetime | None:
    """Return the instant the game's lock window closes, or None with no date.

    A pick may be made strictly before this instant, never at or after it.
    """
    start = game.start_date
    if start is None:
        return None
    if game.start_time_tbd:
        # Only the date is meaningful; its first instant is the safe deadline.
        return datetime.combine(start.astimezone(UTC).date(), time.min, tzinfo=UTC)
    return start


def lock_opens_at(game: Game, lead: timedelta | None = None) -> datetime | None:
    """Return the instant the game's lock window opens, or None with no date."""
    deadline = lock_deadline(game)
    if deadline is None:
        return None
    return deadline - (lock_lead() if lead is None else lead)


def in_lock_window(game: Game, now: datetime, lead: timedelta | None = None) -> bool:
    """Return whether ``now`` is inside the game's lock window (opening included)."""
    deadline = lock_deadline(game)
    if deadline is None:
        return False
    return deadline - (lock_lead() if lead is None else lead) <= now < deadline
