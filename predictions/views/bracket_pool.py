"""The pool standings for a playoff field: members' and models' brackets together."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from predictions.models import PlayoffField
from predictions.services.bracket_build import field_format
from predictions.services.bracket_pool import build_pool


class BracketPoolView(LoginRequiredMixin, TemplateView):
    """Rank every entry the viewer may see, with clinching and elimination scenarios.

    Any signed-in member may open it. Entries are the public ones plus the
    viewer's own, so two members may see slightly different tables.
    """

    template_name = "predictions/bracket_pool.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the ranked rows, the baseline and the scenarios."""
        context = super().get_context_data(**kwargs)
        field = get_object_or_404(
            PlayoffField.objects.select_related("season"),
            season_id=self.kwargs["season"],
            format_slug=self.kwargs["format_slug"],
        )
        fmt = field_format(field)
        pool = build_pool(self.request.user, field, fmt)
        context.update(field=field, fmt=fmt, pool=pool)
        return context
