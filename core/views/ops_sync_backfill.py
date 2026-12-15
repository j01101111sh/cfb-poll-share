"""The backfill wizard: pick seasons and resources, review the plan, confirm."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views import View

from core.forms.backfill_sync import BackfillSyncForm
from core.services.ops_sync import backfill_confirmation, start_blockers
from core.views.ops_access import StaffOnlyMixin
from core.views.ops_sync_page import render_sync_page
from stats.services import manual_sync
from stats.services.backfill import parse_seasons


class OpsBackfillView(StaffOnlyMixin, View):
    """Show the priced plan against the quota, then start on explicit confirmation."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Re-render the page on bad input, show the plan, or start the backfill."""
        form = BackfillSyncForm(request.POST)
        if not form.is_valid():
            return render_sync_page(request, backfill_form=form)
        spec = str(form.cleaned_data["seasons"])
        resources = [str(name) for name in form.cleaned_data["resources"]]
        confirmation = backfill_confirmation(spec, resources)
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
            return redirect("core:ops-sync")
        if start_blockers():
            # Say so rather than queue a sync nothing will run.
            # 200, not an error status: the page is the explanation.
            return render_sync_page(request, status=200)
        try:
            manual_sync.start_backfill(parse_seasons(spec), resources)
        except manual_sync.SyncBusyError:
            return redirect("/ops/sync/?notice=busy")
        return redirect("/ops/sync/?notice=backfill")
