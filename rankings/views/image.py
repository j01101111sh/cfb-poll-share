"""A ranking's top teams as a shareable SVG image (#496)."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.views import View

from core.services.share_card import svg_response
from rankings.models import RankingConfig
from rankings.services.access import require_view
from rankings.services.ranking_results import build_results
from rankings.services.share_card import parse_top, ranking_card


class RankingImageView(LoginRequiredMixin, View):
    """Draw the top 10 or 25 at the chosen week; ``?download=1`` saves the file.

    Access matches the ranking page, so a hidden ranking's picture is as
    closed as the page and a link-only ranking stays link-only.
    """

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Return the card for the ranking named in the URL."""
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_view(request.user, config)
        results = build_results(
            config, request.GET.get("week", ""), request.GET.get("poll", "")
        )
        card = ranking_card(config, results, parse_top(request.GET.get("top", "")))
        return svg_response(card, download=request.GET.get("download", "") != "")
