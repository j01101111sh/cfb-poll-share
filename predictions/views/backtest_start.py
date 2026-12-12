"""Start a historical backtest of a ranking."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from predictions.forms.backtest import BacktestForm
from predictions.services.backtest_runs import BacktestRunError, start_backtest
from rankings.models import RankingConfig
from rankings.services.access import require_edit


class StartBacktestView(LoginRequiredMixin, View):
    """On POST, queue a backtest and open its result page.

    Owner only (403 for anyone else, staff included). Per-user caps turn into an
    error message back on the ranking page.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Validate the form and start the run."""
        config = get_object_or_404(RankingConfig, slug=slug)
        require_edit(request.user, config)
        back = HttpResponseRedirect(reverse("rankings:detail", args=[config.slug]))
        form = BacktestForm(request.POST)
        if not form.is_valid():
            messages.error(
                request, " ".join(str(m) for e in form.errors.values() for m in e)
            )
            return back
        try:
            run = start_backtest(request.user, config, form.cleaned_data["season"])
        except BacktestRunError as error:
            messages.error(request, str(error))
            return back
        return HttpResponseRedirect(
            reverse("predictions:backtest", args=[config.slug, run.run_id])
        )
