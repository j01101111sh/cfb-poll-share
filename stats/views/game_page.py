"""The game page."""

from typing import Any, cast, override

from django.views.generic import TemplateView

from forum.services import access
from forum.services.queries import game_threads
from stats.services.game_page import build_game_page


class GamePageView(TemplateView):
    """One game: teams, kickoff, result, and the forum threads about it.

    The game data is public. The threads are listed only for members who may
    read the forum, through the forum's own visibility rules.
    """

    template_name = "stats/game_page.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the page for the game in the URL and its visible threads."""
        context = super().get_context_data(**kwargs)
        # The <int:pk> URL converter guarantees an int.
        page = build_game_page(cast("int", kwargs["pk"]))
        user = self.request.user
        context["page"] = page
        context["sides"] = (page.away, page.home)
        context["can_read_forum"] = access.can_read(user)
        context["threads"] = list(game_threads(user, page.game.pk)[:20])
        return context
