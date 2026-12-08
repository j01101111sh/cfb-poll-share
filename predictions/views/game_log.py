"""A model's graded game log."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404

from core.services.export_links import export_links
from core.views.htmx_partial import HtmxTemplateView
from predictions.forms.game_log import GameLogFilterForm
from predictions.models import PredictiveModel
from predictions.services.access import require_model_view
from predictions.services.game_log import (
    GameLogFilters,
    build_game_log,
    parse_week,
    week_choices,
)


class GameLogView(LoginRequiredMixin, HtmxTemplateView):
    """List a model's graded picks and the games it was not graded on.

    Anyone who may open the model may read its log. Filters live in the query
    string, so a filtered view is a shareable link, and a stale value is
    ignored rather than raising.
    """

    template_name = "predictions/game_log.html"
    partial_name = "game_log_tables"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the filter form and both paginated tables."""
        context = super().get_context_data(**kwargs)
        try:
            model = PredictiveModel.objects.get(slug=self.kwargs["slug"])
        except PredictiveModel.DoesNotExist:
            raise Http404 from None
        require_model_view(self.request.user, model)
        form = GameLogFilterForm(
            self.request.GET or None, week_choices=week_choices(model)
        )
        data = form.cleaned_data if form.is_valid() else {}
        filters = GameLogFilters(
            week=parse_week(str(data.get("week", ""))),
            outcome=data.get("outcome", ""),
            close_only=bool(data.get("close_only")),
            disagree_only=bool(data.get("disagree_only")),
        )
        log = build_game_log(
            model,
            filters,
            page=self.request.GET.get("page"),
            excluded_page=self.request.GET.get("excluded_page"),
        )
        context.update(
            model=model,
            form=form,
            log=log,
            export_links=export_links(
                "predictions:game-log-export", self.request.GET, model.slug
            ),
        )
        return context
