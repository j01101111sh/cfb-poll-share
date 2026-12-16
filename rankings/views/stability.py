"""How stable a saved weighted ranking's order is when its weights are nudged (#597)."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from rankings.models import RankingConfig
from rankings.models.ranking_config import Mode
from rankings.services.access import require_view
from rankings.services.compute import config_components
from rankings.services.sensitivity import SensitivityReport, sensitivity_for
from rankings.services.stat_checks import StatInfo


def supports_sensitivity(config: RankingConfig) -> bool:
    """Return True for a plain weighted-stat ranking, the only kind with weights to nudge."""
    return config.mode == Mode.FORMULA and not (
        config.is_algebraic or config.is_consensus or config.is_adjusted
    )


class RankingStabilityView(LoginRequiredMixin, TemplateView):
    """Show the sensitivity report of a ranking the member may open.

    Access follows ``rankings.services.access`` (403 when the member may not
    open it). A ranking with no weights to nudge shows a note instead. Reads
    only the local warehouse.
    """

    template_name = "rankings/stability.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the ranking and, for a weighted ranking, its sensitivity report."""
        context = super().get_context_data(**kwargs)
        try:
            config = RankingConfig.objects.get(slug=self.kwargs["slug"])
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_view(self.request.user, config)
        report: SensitivityReport | None = None
        supported = supports_sensitivity(config)
        if supported:
            components = config_components(config)
            info = {
                row.stat.key: StatInfo(
                    row.stat.key,
                    row.stat.higher_is_better,
                    row.stat.label,
                    row.stat.family,
                )
                for row in config.components.select_related("stat")
            }
            report = sensitivity_for(config, components, info)
        context.update(config=config, supported=supported, sensitivity=report)
        return context
