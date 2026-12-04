"""Cancel the running syncs from the operations page."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views import View

from core.views.ops_access import StaffOnlyMixin
from stats.services import manual_sync


class OpsSyncCancelView(StaffOnlyMixin, View):
    """Ask every running sync to stop before its next resource."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Flag the running syncs and go back to the page."""
        cancelled = manual_sync.request_cancel()
        return redirect("/ops/sync/?notice=" + ("cancelled" if cancelled else "idle"))
