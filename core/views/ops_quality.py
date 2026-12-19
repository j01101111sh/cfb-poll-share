"""The staff-only page listing every finding of one data quality check."""

from typing import Any, override

from django.http import Http404
from django.views.generic import TemplateView

from core.services import ops_quality
from core.views.ops_access import StaffOnlyMixin
from core.views.ops_dashboard import OpsDashboardView
from stats.models import SyncRun


class OpsQualityView(StaffOnlyMixin, TemplateView):
    """List a check's stored findings for the latest checked run, or ``?run=<id>``."""

    template_name = "core/ops_quality.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the check, its run and the page of findings.

        Raises:
            Http404: If the check or the run does not exist.
        """
        context = super().get_context_data(**kwargs)
        check = str(self.kwargs["check"])
        if ops_quality.check_label(check) is None:
            raise Http404
        run_id = str(self.request.GET.get("run", ""))
        if run_id:
            run = SyncRun.objects.filter(
                pk=int(run_id) if run_id.isdigit() else 0,
                quality_checked_at__isnull=False,
            ).first()
        else:
            run = ops_quality.latest_checked_run()
        if run is None:
            raise Http404
        page = str(self.request.GET.get("page", "1"))
        context["detail"] = ops_quality.build_check_detail(
            check, run, int(page) if page.isdigit() else 1
        )
        return context


class OpsQualityIndexView(OpsDashboardView):
    """Show the data quality panel on its own page, the Data quality tab."""

    template_name = "core/ops_quality_index.html"

    @override
    def get_panels(self) -> tuple[str, ...]:
        """Return only the quality panel."""
        return ("quality",)
