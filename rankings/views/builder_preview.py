"""The builder's live top-25, swapped in by htmx as the member types."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views import View

from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import RankingConfig
from rankings.services.builder import (
    Preview,
    add_percents,
    build_preview,
    parse_rows,
)
from rankings.services.builder_steps import recipe_summary
from rankings.services.prior_blend import curve_for


class RankingPreviewView(LoginRequiredMixin, View):
    """On POST, score the unsaved recipe and draw the preview panel.

    Nothing is saved. Any signed-in member may preview: it reads only warehouse
    stats, and the preview is the member's own unsaved recipe.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest) -> HttpResponse:
        """Return the preview for the posted options and stat rows."""
        data = request.POST.copy()
        # The title does not affect scoring, so a blank one must not block a preview.
        data["title"] = data.get("title") or "Preview"
        form = RankingBuilderForm(data, instance=RankingConfig())
        rows = parse_rows(data.getlist("stat"), data.getlist("weight"))
        add_percents(rows)
        if not form.is_valid():
            problem = next(iter(form.errors.values()))[0]
            preview = Preview(problem=str(problem))
        else:
            preview = build_preview(form.instance, rows)
        preview.prior_curve = curve_for(form.instance)
        return render(
            request,
            "rankings/builder_preview_update.html",
            {"preview": preview, "summary": recipe_summary(form, rows)},
        )
