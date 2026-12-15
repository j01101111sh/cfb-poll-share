"""The staff-only operations dashboard and its swappable panels."""

import logging
from typing import Any, override

from django.http import Http404
from django.utils import timezone

from core.services.ops_dashboard import (
    PANELS,
    build_panel_context,
)
from core.views.htmx_partial import HtmxTemplateView, wants_partial
from core.views.ops_access import StaffOnlyMixin

logger = logging.getLogger(__name__)


class OpsDashboardView(StaffOnlyMixin, HtmxTemplateView):
    """Show quota, sync runs, worker health and locking on one page.

    Anonymous visitors are sent to sign in; signed-in non-staff get a 404.
    Each panel refreshes on its own through ``OpsPanelView``.
    """

    template_name = "core/ops_dashboard.html"

    def get_panels(self) -> tuple[str, ...]:
        """Return the panels whose data this response needs."""
        return PANELS

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the data of each needed panel."""
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        for panel in self.get_panels():
            context.update(build_panel_context(panel, now))
        context["now"] = now
        return context


class OpsPanelView(OpsDashboardView):
    """Serve one panel for htmx to swap in, or the whole page without htmx."""

    def _panel(self) -> str:
        """Return the panel named in the URL.

        Raises:
            Http404: If the URL names no panel.
        """
        panel = str(self.kwargs["panel"])
        if panel not in PANELS:
            raise Http404
        return panel

    @override
    def get_partial_name(self) -> str:
        """Return the ``<panel>_panel`` partial named in the URL."""
        return f"{self._panel()}_panel"

    @override
    def get_panels(self) -> tuple[str, ...]:
        """Build only the requested panel when htmx asked for just that."""
        panel = self._panel()
        return (panel,) if wants_partial(self.request) else PANELS
