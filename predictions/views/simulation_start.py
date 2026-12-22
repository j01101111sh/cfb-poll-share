"""Start an as-of-week simulation of a model."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from predictions.forms.simulation import SimulationForm
from predictions.models import PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.simulation_estimates import SimulationError
from predictions.services.simulation_runs import start_simulation


class StartSimulationView(LoginRequiredMixin, View):
    """On POST, queue a simulation and open its result page.

    Owner only (403 for anyone else, staff included). Per-user caps turn into an
    error message back on the model page.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Validate the form and start the run."""
        model = get_object_or_404(PredictiveModel, slug=slug)
        require_model_edit(request.user, model)
        back = HttpResponseRedirect(
            reverse("predictions:model", args=[model.slug]) + "?tab=activity"
        )
        form = SimulationForm(request.POST)
        if not form.is_valid():
            messages.error(
                request, " ".join(str(m) for e in form.errors.values() for m in e)
            )
            return back
        try:
            run = start_simulation(
                request.user,
                model,
                form.cleaned_data["season"],
                form.cleaned_data["week"],
            )
        except SimulationError as error:
            messages.error(request, str(error))
            return back
        return HttpResponseRedirect(
            reverse("predictions:simulation", args=[model.slug, run.run_id])
        )
