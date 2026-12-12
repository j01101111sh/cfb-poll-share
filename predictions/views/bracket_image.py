"""A bracket's picks as a shareable SVG image (#496)."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.views import View

from core.services.share_card import svg_response
from predictions.models import Bracket
from predictions.services.bracket_access import require_bracket_view
from predictions.services.share_card import bracket_card_for


class BracketImageView(LoginRequiredMixin, View):
    """Draw the bracket's picks and how they stand; ``?download=1`` saves the file.

    Access matches the bracket page.
    """

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Return the card for the bracket named in the URL."""
        bracket = get_object_or_404(
            Bracket.objects.select_related("field__season"), slug=slug
        )
        require_bracket_view(request.user, bracket)
        return svg_response(
            bracket_card_for(bracket), download=request.GET.get("download", "") != ""
        )
