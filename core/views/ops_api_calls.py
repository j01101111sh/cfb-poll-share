"""Staff pages that list and inspect every logged CFBD API call."""

from typing import Any, override

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.views import View
from django.views.generic import TemplateView

from core.forms.ops_api_calls import ApiCallFilterForm
from core.services import ops_api_calls
from core.views.ops_access import StaffOnlyMixin
from stats.models import ApiCallLog, RawResponse
from stats.services import api_call_preview


class OpsApiCallsView(StaffOnlyMixin, TemplateView):
    """A filterable, paged list of API calls across all sync runs."""

    template_name = "core/ops_api_calls.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the filter form and the table for the current page."""
        context = super().get_context_data(**kwargs)
        form = ApiCallFilterForm(self.request.GET)
        # An invalid filter shows its errors and no rows, rather than a wrong list.
        calls = (
            ops_api_calls.filter_calls(form.cleaned_data)
            if form.is_valid()
            else ApiCallLog.objects.none()
        )
        page = ops_api_calls.paginate(calls, self.request.GET.get("page"))
        context.update(
            filter_form=form,
            page_obj=page,
            calls_table=ops_api_calls.build_list_table(list(page)),
            total=page.paginator.count,
        )
        return context


class OpsApiCallView(StaffOnlyMixin, TemplateView):
    """One API call: its request, outcome and archived response."""

    template_name = "core/ops_sync_call.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the call, its optional run and the pretty-printed response."""
        context = super().get_context_data(**kwargs)
        call = get_object_or_404(
            ApiCallLog.objects.select_related("sync_run"), pk=kwargs["pk"]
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


class OpsApiCallBodyView(StaffOnlyMixin, View):
    """Download the whole archived response of a call as a JSON file."""

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Return the stored body, or 404 when none was kept."""
        response = RawResponse.objects.filter(call_id=pk).select_related("body").first()
        if response is None:
            raise Http404
        # A failed call's body may be HTML or plain text, so serve it as text.
        reply = HttpResponse(
            api_call_preview.body_text(response.body),
            content_type="application/json" if response.ok else "text/plain",
        )
        extension = "json" if response.ok else "txt"
        reply["Content-Disposition"] = (
            f'attachment; filename="api-call-{pk}.{extension}"'
        )
        return reply
