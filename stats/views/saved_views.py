"""Create, list, rename and delete a member's saved leaderboard views."""

import logging
from typing import Any, override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from stats.models import LeaderboardBoard
from stats.services.column_preferences import return_query
from stats.services.saved_views import (
    InvalidSavedViewError,
    SavedViewNotFoundError,
    create_view,
    delete_view,
    rename_view,
    saved_views,
)

logger = logging.getLogger(__name__)

_BOARD_URLS = {
    LeaderboardBoard.TEAM: "stats:leaderboards",
    LeaderboardBoard.PLAYER: "stats:player-leaderboards",
}


class SavedViewsListView(LoginRequiredMixin, TemplateView):
    """Page listing the signed-in member's saved views with rename and delete."""

    template_name = "stats/saved_views.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the member's views."""
        context = super().get_context_data(**kwargs)
        context["views"] = saved_views(self.request.user)
        return context


class SaveViewView(LoginRequiredMixin, View):
    """Save the board a member is looking at as a named view (POST only)."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Save the posted settings, then return to the board they came from."""
        board = request.POST.get("board", "")
        try:
            create_view(
                request.user,
                request.POST.get("name", ""),
                board,
                request.POST.get("category", ""),
                request.POST.get("cols", ""),
                request.POST.dict(),
            )
            messages.success(request, "Your view was saved to the account menu.")
        except InvalidSavedViewError as error:
            logger.debug("Rejected a saved view: %s", error)
            messages.error(request, str(error))
        url_name = (
            _BOARD_URLS.get(LeaderboardBoard(board))
            if board in LeaderboardBoard.values
            else None
        )
        target = reverse(url_name or "stats:leaderboards")
        query = return_query(request.POST.dict())
        return HttpResponseRedirect(f"{target}?{query}" if query else target)


class RenameSavedViewView(LoginRequiredMixin, View):
    """Rename one of the member's own views (POST only)."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Rename view ``pk``; someone else's view is a 404."""
        try:
            rename_view(request.user, pk, request.POST.get("name", ""))
            messages.success(request, "The view was renamed.")
        except SavedViewNotFoundError as error:
            raise Http404("No such saved view.") from error
        except InvalidSavedViewError as error:
            messages.error(request, str(error))
        return HttpResponseRedirect(reverse("stats:saved-views"))


class DeleteSavedViewView(LoginRequiredMixin, View):
    """Delete one of the member's own views (POST only)."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Delete view ``pk``; someone else's view is a 404."""
        try:
            delete_view(request.user, pk)
        except SavedViewNotFoundError as error:
            raise Http404("No such saved view.") from error
        messages.success(request, "The view was deleted.")
        return HttpResponseRedirect(reverse("stats:saved-views"))
