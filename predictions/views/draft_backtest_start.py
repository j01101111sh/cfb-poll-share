"""Start a backtest of the ranking builder's unsaved recipe (#598)."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from core.views.htmx_partial import wants_partial
from predictions.services.backtest_runs import (
    LONG_SEASONS,
    QUICK_SEASONS,
    BacktestRunError,
    start_draft_backtest,
)
from rankings.services.draft import recipe_from_post


class StartDraftBacktestView(LoginRequiredMixin, View):
    """On POST, queue a backtest of the posted recipe and show where it stands.

    Any signed-in member may try their own unsaved recipe; nothing is saved and
    the per-user caps of saved backtests apply. htmx gets the result panel;
    without JavaScript the member lands on the result page.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest) -> HttpResponse:
        """Validate the recipe, start the run and answer."""
        recipe = recipe_from_post(
            request.POST.dict(),
            request.POST.getlist("stat"),
            request.POST.getlist("weight"),
        )
        seasons = LONG_SEASONS if request.POST.get("seasons") == "3" else QUICK_SEASONS
        user_id = getattr(request.user, "pk", 0)
        try:
            run = start_draft_backtest(user_id, recipe, seasons)
        except BacktestRunError as error:
            if wants_partial(request):
                return render(
                    request,
                    "predictions/draft_backtest.html#draft_backtest_body",
                    {"error": str(error)},
                )
            messages.error(request, str(error))
            return HttpResponseRedirect(reverse("rankings:new"))
        if wants_partial(request):
            return render(
                request,
                "predictions/draft_backtest.html#draft_backtest_body",
                {"run": run, "waiting": True},
            )
        return HttpResponseRedirect(
            reverse("predictions:draft-backtest", args=[run.run_id])
        )
