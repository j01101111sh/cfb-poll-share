"""Download of a ranking's results."""

from typing import override

from django.http import Http404, HttpRequest

from core.services.export_stream import ExportFormat, ExportTable
from core.views.export import ExportView
from rankings.models import RankingConfig
from rankings.services.access import require_view
from rankings.services.ranking_export import ranking_export


class RankingExportView(ExportView):
    """Export a ranking's results; ``?week=`` and ``?poll=`` work as on the page.

    Anyone who may open the ranking may export it; one they may not open
    answers 403, and an unknown slug 404. A ranking has one row per team, so
    it is small enough to offer Excel, which is built in memory.
    """

    formats = frozenset(ExportFormat)

    @override
    def build_export(self, request: HttpRequest, **kwargs: object) -> ExportTable:
        """Return the ranking's results after checking the viewer may see it."""
        try:
            config = RankingConfig.objects.get(slug=kwargs["slug"])
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_view(request.user, config)
        return ranking_export(
            config, request.GET.get("week", ""), request.GET.get("poll", "")
        )
