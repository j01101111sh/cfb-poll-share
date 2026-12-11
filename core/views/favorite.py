"""Pin or unpin a team, conference or model from any page."""

import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
)
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from core.services.favorites import FavoriteError, FavoriteKind, set_favorite

logger = logging.getLogger(__name__)


class FavoriteSetView(LoginRequiredMixin, View):
    """Handle the pin button's POST: ``kind``, ``id``, ``pinned`` and ``next``.

    Members only, and a member can only change their own pins. Without
    JavaScript the form posts and the member lands back on ``next``, which must
    be on this site.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest) -> HttpResponse:
        """Apply the change and redirect back."""
        try:
            kind = FavoriteKind(request.POST.get("kind", ""))
            pk = int(request.POST.get("id", ""))
        except ValueError:
            return HttpResponseBadRequest("Unknown favorite.")
        pinned = request.POST.get("pinned") == "1"
        try:
            set_favorite(request.user, kind, pk, pinned=pinned)  # ty: ignore[invalid-argument-type]  # LoginRequiredMixin guarantees a real user
        except FavoriteError as error:
            messages.error(request, str(error))
        target = request.POST.get("next", "")
        if url_has_allowed_host_and_scheme(
            target,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return HttpResponseRedirect(target)
        return redirect("core:home")
