"""Take a CFBD quota snapshot on demand from the operations page."""

import logging

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views import View

from core.views.ops_access import StaffOnlyMixin
from stats.services import quota_monitor
from stats.services.cfbd_errors import CfbdError

logger = logging.getLogger(__name__)


class OpsQuotaCheckView(StaffOnlyMixin, View):
    """Call ``/info`` once and save the result, whatever ``SYNC_ENABLED`` says."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Take the snapshot and go back to the dashboard with the outcome."""
        try:
            snapshot = quota_monitor.check_quota_now()
        except CfbdError as error:
            logger.warning("The manual quota check failed: %s", error)
            messages.error(request, f"The quota check failed: {error}")
        else:
            if snapshot.used is None or snapshot.limit is None:
                messages.success(request, "Quota checked; CFBD did not report counts.")
            else:
                messages.success(
                    request,
                    f"Quota checked: {snapshot.used} of {snapshot.limit} calls used.",
                )
        return redirect("core:ops-dashboard")
