"""A simulation's result page, polled until the run finishes."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404

from core.views.htmx_partial import HtmxTemplateView
from predictions.models import PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.simulation_chart import build_simulation_chart
from predictions.services.simulation_runs import RunStatus, get_run
from predictions.services.simulation_table import build_simulation_table


class SimulationResultView(LoginRequiredMixin, HtmxTemplateView):
    """Show a run: a waiting note while it works, then the report.

    Owner only. A run that is gone (expired after a day) or that belongs to
    another model is a 404.
    """

    template_name = "predictions/simulation.html"
    partial_name = "simulation_body"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the model, the run and, when done, the report and table."""
        context = super().get_context_data(**kwargs)
        try:
            model = PredictiveModel.objects.get(slug=self.kwargs["slug"])
        except PredictiveModel.DoesNotExist:
            raise Http404 from None
        require_model_edit(self.request.user, model)
        run = get_run(self.kwargs["run_id"])
        if run is None or run.model_slug != model.slug:
            raise Http404
        report = run.report if run.status is RunStatus.DONE else None
        context.update(
            model=model,
            run=run,
            waiting=run.status is RunStatus.QUEUED,
            report=report,
            table=build_simulation_table(report) if report else None,
            chart=build_simulation_chart(report) if report else None,
        )
        return context
