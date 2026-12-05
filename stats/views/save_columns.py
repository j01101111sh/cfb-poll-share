"""Save or clear a member's default leaderboard columns."""

import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from stats.models import LeaderboardBoard
from stats.services.column_preferences import (
    InvalidColumnPreferenceError,
    clear_columns,
    save_columns,
)

logger = logging.getLogger(__name__)

_BOARD_URLS = {
    LeaderboardBoard.TEAM: "stats:leaderboards",
    LeaderboardBoard.PLAYER: "stats:player-leaderboards",
}


class SaveColumnsView(LoginRequiredMixin, View):
    """Handle the "save as my default" and "clear my default" buttons.

    Only POST is defined, so a link cannot change anything. It acts on the signed-in member's own preference and sends them
    back to the board they came from; the return address is built from the board
    name plus the query string, never from a URL the form supplies.
    """

    def post(self, request: HttpRequest) -> HttpResponse:
        """Save or clear the default for ``board`` and ``category``."""
        board = request.POST.get("board", "")
        category = request.POST.get("category", "")
        try:
            if request.POST.get("action") == "clear":
                clear_columns(request.user, board, category)
                messages.success(request, "Your default columns were cleared.")
            else:
                save_columns(
                    request.user, board, category, request.POST.get("cols", "")
                )
                messages.success(request, "Your default columns were saved.")
        except InvalidColumnPreferenceError as error:
            logger.debug("Rejected a column preference: %s", error)
            messages.error(request, str(error))
        url_name = (
            _BOARD_URLS.get(LeaderboardBoard(board))
            if board in LeaderboardBoard.values
            else None
        )
        target = reverse(url_name or "stats:leaderboards")
        query = request.POST.get("query", "")
        destination = f"{target}?{query}" if query else target
        # The path is fixed above, but check the whole address stays on this site.
        if not url_has_allowed_host_and_scheme(
            destination,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            destination = target
        return HttpResponseRedirect(destination)
