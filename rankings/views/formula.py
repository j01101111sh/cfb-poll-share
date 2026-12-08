"""Build a formula ranking, or change one you own, with a live preview."""

import logging
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.forms.formula_ranking import FormulaRankingForm
from rankings.models import RankingConfig
from rankings.services.access import require_edit
from rankings.services.builder import Preview, picker_groups
from rankings.services.formula_builder import (
    build_formula_preview,
    save_formula_ranking,
)
from rankings.services.prior_blend import curve_for

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/formula.html"
# The stat names the quick reference shows as examples.
EXAMPLE = "(points_per_game - points_allowed_per_game) + 0.5 * strength_of_schedule"


class FormulaRankingView(LoginRequiredMixin, View):
    """Create a formula ranking (no slug) or edit one the member owns (slug).

    A POST saves the ranking, or shows the problems. The page works without
    JavaScript: the formula is one text field. With it, the preview updates as
    the member types and a stat can be inserted from the list. Only the owner
    may edit; staff and other members get 403.
    """

    def _config(self, slug: str | None, request: HttpRequest) -> RankingConfig:
        """Return the ranking being edited, or a blank one when creating."""
        if slug is None:
            return RankingConfig()
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(request.user, config)
        if not config.is_algebraic:
            # A ranking keeps the kind it was created as.
            raise Http404
        return config

    def _page(
        self, request: HttpRequest, config: RankingConfig, form: FormulaRankingForm
    ) -> HttpResponse:
        """Draw the builder with the preview of the current formula."""
        # A form with errors shows them instead of a preview.
        preview: Preview | None = None
        if not form.is_bound and config.formula:
            preview = build_formula_preview(config, config.formula)
            preview.prior_curve = curve_for(config)
        context: dict[str, Any] = {
            "config": config,
            "form": form,
            "groups": picker_groups(),
            "preview": preview,
            "example": EXAMPLE,
        }
        return render(request, TEMPLATE, context)

    def get(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Show a blank or existing formula ranking."""
        config = self._config(slug, request)
        return self._page(request, config, FormulaRankingForm(instance=config))

    def post(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Save the ranking, or show what is wrong."""
        config = self._config(slug, request)
        form = FormulaRankingForm(request.POST, instance=config)
        if not form.is_valid():
            return self._page(request, config, form)
        saved = save_formula_ranking(form.instance, cast(User, request.user))
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))


class FormulaPreviewView(LoginRequiredMixin, View):
    """On POST, score the unsaved formula and draw the preview panel.

    Nothing is saved. Any signed-in member may preview: it reads only warehouse
    stats, and the preview is the member's own unsaved recipe.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest) -> HttpResponse:
        """Return the preview for the posted options and formula."""
        data = request.POST.copy()
        # The title and visibility do not affect scoring, so blanks must not block a preview.
        data["title"] = data.get("title") or "Preview"
        form = FormulaRankingForm(data, instance=RankingConfig())
        text = data.get("formula", "")
        form.is_valid()
        # The formula field has its own message; any other field problem blocks scoring.
        other = [name for name in form.errors if name not in {"formula", "visibility"}]
        if other:
            problem = str(form.errors[other[0]][0])
            preview = Preview(problem=problem)
        else:
            preview = build_formula_preview(form.instance, text)
        preview.prior_curve = curve_for(form.instance)
        return render(request, "rankings/builder_preview.html", {"preview": preview})
