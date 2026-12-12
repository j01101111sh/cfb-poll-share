"""Context that fills the account menu's saved leaderboard views."""

from django.http import HttpRequest

from stats.services.saved_views import MENU_LIMIT, SavedViewLink, saved_views


def saved_view_links(request: HttpRequest) -> dict[str, list[SavedViewLink]]:
    """Add ``saved_view_links``: the member's first views, empty for visitors."""
    user = getattr(request, "user", None)
    return {"saved_view_links": saved_views(user, MENU_LIMIT)}
