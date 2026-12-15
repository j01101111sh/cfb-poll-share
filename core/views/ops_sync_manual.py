"""Start an incremental sync or a one-week re-sync after a priced confirmation."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views import View

from core.forms.manual_sync import ManualSyncForm
from core.services.ops_sync import manual_confirmation, start_blockers
from core.views.ops_access import StaffOnlyMixin
from core.views.ops_sync_page import render_sync_page
from stats.services import manual_sync


class OpsManualSyncView(StaffOnlyMixin, View):
    """Two steps in one POST endpoint: show the call estimate, then start on confirm."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Re-render the page on bad input, show the estimate, or start the sync."""
        form = ManualSyncForm(request.POST)
        if not form.is_valid():
            return render_sync_page(request, manual_form=form)
        season = int(form.cleaned_data["season"])
        raw_week = form.cleaned_data["week"]
        week = None if raw_week is None else int(raw_week)
        confirmation = manual_confirmation(season, week)
        if not form.cleaned_data["confirm"]:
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
            return redirect("core:ops-sync")
        if start_blockers():
            # Say so rather than queue a sync nothing will run.
            # 200, not an error status: the page is the explanation.
            return render_sync_page(request, status=200)
        try:
            manual_sync.start_manual_sync(season, week)
        except manual_sync.SyncBusyError:
            return redirect("/ops/sync/?notice=busy")
        return redirect("/ops/sync/?notice=manual")
