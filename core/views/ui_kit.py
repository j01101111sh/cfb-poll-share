"""Staff-only page that shows every layout partial with sample data."""

from typing import Any, override

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.views.generic import TemplateView

from core.services.ui_kit import build_samples, can_view_ui_kit


class UiKitView(TemplateView):
    """Render the UI kit, used to check the layout at each screen width.

    Anyone who is not active staff gets a 404, so the page stays invisible.
    Sign in through the admin first.
    """

    template_name = "core/ui_kit.html"

    @override
    def dispatch(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Refuse everyone the access service does not allow."""
        if not can_view_ui_kit(request.user):
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the samples and a sample toast.

        The sample nav replaces the context processor's, which is still empty
        while no section page exists.
        """
        context = super().get_context_data(**kwargs)
        samples = build_samples(self.request.GET, self.request.path)
        messages.info(self.request, "This is a sample toast.")
        context.update(
            filter_form=samples.filter_form,
            table=samples.table,
            page_obj=samples.page,
            empty_table=samples.empty_table,
            primary_nav=samples.nav,
        )
        return context
