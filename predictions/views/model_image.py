"""A model's scorecard as a shareable SVG image (#496)."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.views import View

from core.services.share_card import svg_response
from predictions.models import PredictiveModel
from predictions.services.access import require_model_view
from predictions.services.scorecard import build_scorecard
from predictions.services.share_card import scorecard_card


class ModelImageView(LoginRequiredMixin, View):
    """Draw the scorecard for the chosen season; ``?download=1`` saves the file.

    Anyone who may open the model page may fetch its picture. A model that has
    not locked has no graded picks, so it has nothing to draw.
    """

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Return the scorecard card for the model named in the URL."""
        try:
            model = PredictiveModel.objects.get(slug=slug)
        except PredictiveModel.DoesNotExist:
            raise Http404 from None
        require_model_view(request.user, model)
        card = build_scorecard(model, request.GET.get("season", ""))
        if not card.graded:
            raise Http404
        return svg_response(
            scorecard_card(model, card), download=request.GET.get("download", "") != ""
        )
