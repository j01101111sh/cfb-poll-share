"""The weekly slate page and its redirect to the current week."""

from typing import Any, cast, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from predictions.forms.weekly_slate import WeeklySlateFilterForm
from predictions.services.weekly_slate import (
    VIEW_ALL,
    build_slate,
    default_season_for_slate,
    default_week,
    season_years,
    weeks_available,
)
from stats.models import SeasonType


def _filters(request: HttpRequest) -> tuple[WeeklySlateFilterForm, int, str, str]:
    """Return the bound form and the season, part and view it resolves to.

    A missing or stale value falls back to its default, so a shared link
    never breaks.
    """
    years = season_years()
    choices = [(str(y), str(y)) for y in years]
    form = WeeklySlateFilterForm(request.GET or None, season_choices=choices)
    cleaned = form.cleaned_data if form.is_valid() else {}
    season = (
        int(cleaned["season"]) if cleaned.get("season") else default_season_for_slate()
    )
    part = str(cleaned.get("part") or SeasonType.REGULAR.value)
    view = str(cleaned.get("view") or VIEW_ALL)
    if not form.is_bound or not form.is_valid():
        form = WeeklySlateFilterForm(
            {"season": str(season), "part": part, "view": view},
            season_choices=choices,
        )
    return form, season, part, view


class WeeklySlateRedirectView(LoginRequiredMixin, View):
    """Send ``/predictions/week/`` to the week that is next up."""

    def get(self, request: HttpRequest) -> HttpResponse:
        """Redirect to the slate for the default week, keeping the filters."""
        _, season, part, view = _filters(request)
        week = default_week(season, part)
        url = reverse("predictions:week", kwargs={"week": week})
        return redirect(f"{url}?season={season}&part={part}&view={view}")


class WeeklySlateView(LoginRequiredMixin, TemplateView):
    """Every game of one week with the picks each visible model locked.

    Models the viewer may not see never appear, and neither does a pick that
    has not locked. Filters live in the query string so a view is a link.
    """

    template_name = "predictions/weekly_slate.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the filters, the slate and previous/next week links."""
        context = super().get_context_data(**kwargs)
        form, season, part, view = _filters(self.request)
        week = cast("int", kwargs["week"])
        weeks = weeks_available(season, part)
        query = f"?season={season}&part={part}&view={view}"
        prev_week = max((w for w in weeks if w < week), default=None)
        next_week = min((w for w in weeks if w > week), default=None)

        def link(target: int | None) -> str | None:
            """Return the URL of week ``target`` with the current filters."""
            if target is None:
                return None
            return reverse("predictions:week", kwargs={"week": target}) + query

        context.update(
            form=form,
            slate=build_slate(
                self.request.user, season, week, season_type=part, view=view
            ),
            prev_url=link(prev_week),
            next_url=link(next_week),
            part_label=SeasonType(part).label,
        )
        return context
