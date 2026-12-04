"""Access rule shared by the staff-only operations pages."""

from typing import override

from django.http import Http404, HttpRequest, HttpResponse
from django.views import View

from core.services.ops_dashboard import can_view_ops_dashboard


class StaffOnlyMixin(View):
    """Answer 404 to everyone but active staff, so the pages stay invisible."""

    @override
    def dispatch(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Refuse everyone the access service does not allow."""
        if not can_view_ops_dashboard(request.user):
            raise Http404
        return super().dispatch(request, *args, **kwargs)
