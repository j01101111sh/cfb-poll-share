"""The predictive leaderboard page."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin

from core.views.htmx_partial import HtmxTemplateView
from predictions.forms.leaderboard import LeaderboardFilterForm
from predictions.services.leaderboard import (
    SORT_SU,
    BoardFilters,
    build_leaderboard,
    default_season,
    season_choices,
)


class LeaderboardView(LoginRequiredMixin, HtmxTemplateView):
    """Rank public models by owner for one season (or all seasons).

    The season lives in the query string so a view is a shareable link. With
    no season given the newest one is shown.
    """

    template_name = "predictions/leaderboard.html"
    partial_name = "leaderboard_tables"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the season form and the leaderboard."""
        context = super().get_context_data(**kwargs)
        choices = season_choices()
        form = LeaderboardFilterForm(self.request.GET or None, season_choices=choices)
        is_valid = form.is_valid()
        valid = is_valid and "season" in self.request.GET
        season = str(form.cleaned_data["season"]) if valid else default_season()
        sort = str(form.cleaned_data["sort"] or SORT_SU) if is_valid else SORT_SU
        filters = form.board_filters() if is_valid else BoardFilters()
        if not valid:
            form = LeaderboardFilterForm(
                {**self.request.GET.dict(), "season": season, "sort": sort},
                season_choices=choices,
            )
        context.update(
            form=form,
            filtered=filters.active,
            empty_ranked=(
                "No ranked model matches."
                if filters.active
                else "No model has enough graded games yet."
            ),
            empty_provisional=(
                "No provisional model matches."
                if filters.active
                else "No provisional models."
            ),
            board=build_leaderboard(season, sort, filters),
            season_label=dict(choices).get(season, "All seasons"),
        )
        return context
