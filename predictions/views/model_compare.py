"""Compare two predictive models, such as two versions of one model (#600)."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from predictions.models import PredictiveModel
from predictions.services.access import require_model_view
from predictions.services.version_compare import compare_models


class ModelCompareView(LoginRequiredMixin, TemplateView):
    """Show two models' scorecards side by side, the matched games and the recipe diff.

    Parameters: ``a`` and ``b`` (model slugs) and optionally ``season``. Any
    signed-in member may open a model by its link, so any pair may be compared.
    A slug that names nothing shows a message. Reads stored grades only.
    """

    template_name = "predictions/model_compare.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the form state and, when both models resolve, the comparison."""
        context = super().get_context_data(**kwargs)
        get = self.request.GET
        slug_a, slug_b = get.get("a", "").strip(), get.get("b", "").strip()
        found = {
            m.slug: m for m in PredictiveModel.objects.filter(slug__in=[slug_a, slug_b])
        }
        model_a, model_b = found.get(slug_a), found.get(slug_b)
        missing = [
            label
            for label, slug, model in (("A", slug_a, model_a), ("B", slug_b, model_b))
            if slug and model is None
        ]
        for model in (model_a, model_b):
            if model is not None:
                require_model_view(self.request.user, model)
        context.update(
            slug_a=slug_a,
            slug_b=slug_b,
            missing=missing,
            comparison=(
                compare_models(model_a, model_b, get.get("season", ""))
                if model_a is not None and model_b is not None
                else None
            ),
        )
        return context
