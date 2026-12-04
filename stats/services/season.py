"""Which football season is "current" on a given day."""

from datetime import UTC, date, datetime

# The season runs from late August into the January bowl games and playoff, so
# January to July still belong to the season that started the previous year.
FIRST_MONTH_OF_NEW_SEASON = 8


def current_season(today: date | None = None) -> int:
    """Return the season in progress, or just finished, on ``today``.

    January to July map to the previous calendar year (bowl games and the
    playoff are played in January); August to December map to the calendar year.

    Args:
        today: The date to resolve; the current UTC date by default.
    """
    day = today if today is not None else datetime.now(UTC).date()
    return day.year if day.month >= FIRST_MONTH_OF_NEW_SEASON else day.year - 1
