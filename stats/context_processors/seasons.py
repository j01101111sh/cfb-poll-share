"""Context that tells templates whether season filters are worth showing."""

from collections.abc import Callable

from django.http import HttpRequest

from stats.services.loaded_seasons import has_multiple_seasons


def season_filters(request: HttpRequest) -> dict[str, Callable[[], bool]]:
    """Add ``has_multiple_seasons``, a lazy flag templates use to hide season filters.

    Django templates call a callable on first use, so pages without a season
    control never run the query, and a page that uses it more than once runs it
    once.
    """
    cache: list[bool] = []

    def flag() -> bool:
        """Return the flag, asking the database only the first time."""
        if not cache:
            cache.append(has_multiple_seasons())
        return cache[0]

    return {"has_multiple_seasons": flag}
