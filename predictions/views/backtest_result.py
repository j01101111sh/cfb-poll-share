"""A backtest's result page, polled until the run finishes."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404

from core.views.htmx_partial import HtmxTemplateView
from predictions.services.backtest_runs import RunStatus, get_run
from rankings.models import RankingConfig
from rankings.services.access import require_edit


class BacktestResultView(LoginRequiredMixin, HtmxTemplateView):
    """Show a run: a waiting note while it works, then the report.

    Owner only. A run that is gone (expired after a day) or that belongs to
    another ranking is a 404.
    """

    template_name = "predictions/backtest.html"
    partial_name = "backtest_body"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the ranking, the run and, when done, the report."""
        context = super().get_context_data(**kwargs)
        try:
            config = RankingConfig.objects.get(slug=self.kwargs["slug"])
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(self.request.user, config)
        run = get_run(self.kwargs["run_id"])
        if run is None or run.ranking_slug != config.slug:
            raise Http404
        context.update(
            config=config,
            run=run,
            waiting=run.status is RunStatus.QUEUED,
            report=run.report if run.status is RunStatus.DONE else None,
        )
        return context
