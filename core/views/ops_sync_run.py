"""Staff pages showing the CFBD calls and responses behind one sync run."""

from typing import Any, override

from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from core.services.ops_sync_run import build_calls_table
from core.views.ops_access import StaffOnlyMixin
from stats.models import ApiCallLog, RawResponse, SyncRun
from stats.services import api_call_preview, manual_sync
from stats.services.recent_sync_runs import describe_run_scope
from stats.services.run_progress import run_progress


class OpsSyncRunView(StaffOnlyMixin, TemplateView):
    """One sync run: its outcome, error and every API call it made."""

    template_name = "core/ops_sync_run.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the run, a description of its scope and the calls table."""
        context = super().get_context_data(**kwargs)
        run = get_object_or_404(SyncRun, pk=kwargs["pk"])
        context.update(
            run=run,
            scope=describe_run_scope(run),
            progress=run_progress(run),
            restartable=manual_sync.is_restartable(run),
            calls_table=build_calls_table(run),
        )
        return context


class OpsSyncCallView(StaffOnlyMixin, TemplateView):
    """One API call of a run: its request, outcome and archived response."""

    template_name = "core/ops_sync_call.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the call and, the pretty-printed response when one was kept."""
        context = super().get_context_data(**kwargs)
        # Scoping by run keeps a call from showing under a run it did not belong to.
        call = get_object_or_404(
            ApiCallLog.objects.select_related("sync_run"),
            pk=kwargs["call_pk"],
            sync_run_id=kwargs["pk"],
        )
        response = RawResponse.objects.filter(call=call).first()
        context.update(
            call=call,
            run=call.sync_run,
            params_text=api_call_preview.format_params(call.params),
            response=response,
            preview=None
            if response is None
            else api_call_preview.preview_body(response),
        )
        return context
