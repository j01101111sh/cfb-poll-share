"""A frozen clock for tests of locks, schedules and season boundaries."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime

import time_machine

# A Saturday in week 1 of the 2026 season, noon US Eastern, as aware UTC.
DEFAULT_FROZEN_AT = datetime(2026, 9, 5, 16, 0, tzinfo=UTC)


@contextmanager
def frozen_clock(at: datetime = DEFAULT_FROZEN_AT) -> Generator[time_machine.Traveller]:
    """Stop the clock at ``at`` until the block exits.

    Time does not tick while frozen. Use the yielded traveller's ``move_to`` or
    ``shift`` to step past a kickoff or a scheduled run.

    Args:
        at: An aware datetime. Naive datetimes are refused, because the project
            stores every datetime as aware UTC.

    Raises:
        ValueError: If ``at`` is naive.
    """
    if at.tzinfo is None or at.utcoffset() is None:
        msg = "frozen_clock needs an aware datetime, for example tzinfo=UTC."
        raise ValueError(msg)
    with time_machine.travel(at, tick=False) as traveller:
        yield traveller
