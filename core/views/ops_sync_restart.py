"""Restart a failed sync from its run page, after a priced confirmation."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from core.services.ops_sync import restart_confirmation, start_blockers
from core.views.ops_access import StaffOnlyMixin
from core.views.ops_sync_page import render_sync_page
from stats.models import SyncRun
from stats.services import manual_sync


class OpsSyncRestartView(StaffOnlyMixin, View):
    """Two steps in one POST endpoint: show the remaining calls, then restart."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Show the estimate, or on confirm queue a resume of the failed run."""
        run = get_object_or_404(SyncRun, pk=pk)
        if not manual_sync.is_restartable(run):
            # Already resumed, still running or not a kind with a restart.
            return redirect("core:ops-sync-run", pk=run.pk)
        confirmation = restart_confirmation(run)
        if request.POST.get("confirm") != "on":
            return render(
                request,
                "core/ops_sync_confirm.html",
                {
                    "confirmation": confirmation,
                    "action": request.path,
                    "blockers": start_blockers(),
                },
            )
        if not confirmation.can_confirm:
            # Re-check on the second step: the quota may have moved since.
            return redirect("core:ops-sync-run", pk=run.pk)
        if start_blockers():
            return render_sync_page(request, status=200)
        try:
            manual_sync.start_restart(run)
        except manual_sync.SyncBusyError:
            return redirect("/ops/sync/?notice=busy")
        return redirect("/ops/sync/?notice=restart")
