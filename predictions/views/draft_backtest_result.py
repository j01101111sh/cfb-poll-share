"""The result of a try-before-save backtest, polled until it finishes (#598)."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404

from core.views.htmx_partial import HtmxTemplateView
from predictions.services.backtest_runs import RunStatus, get_run


class DraftBacktestView(LoginRequiredMixin, HtmxTemplateView):
    """Show a draft run: a waiting note, then one report per season tested.

    Only the member who started it may open it; an expired or foreign run is a 404.
    """

    template_name = "predictions/draft_backtest.html"
    partial_name = "draft_backtest_body"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the run and, when done, its reports."""
        context = super().get_context_data(**kwargs)
        run = get_run(self.kwargs["run_id"])
        if (
            run is None
            or run.draft is None
            or run.owner_id != getattr(self.request.user, "pk", None)
        ):
            raise Http404
        context.update(
            run=run,
            waiting=run.status is RunStatus.QUEUED,
            error=run.error,
            reports=run.reports if run.status is RunStatus.DONE else (),
        )
        return context
