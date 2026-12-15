"""Access rule shared by the staff-only operations pages."""

from typing import override

from django.http import HttpRequest, HttpResponse
from django.views import View

from core.services.ops_dashboard import can_view_ops_dashboard
from core.views.access_denied import refuse_access


class StaffOnlyMixin(View):
    """Send anonymous visitors to sign in and answer 404 to signed-in non-staff."""

    @override
    def dispatch(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Refuse everyone the access service does not allow."""
        if not can_view_ops_dashboard(request.user):
            return refuse_access(request)
        return super().dispatch(request, *args, **kwargs)
