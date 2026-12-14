"""Admin for the CFBD request log: readable params and a link to the response."""

import json

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import ApiCallLog
from stats.services import api_call_preview


@admin.register(ApiCallLog)
class ApiCallLogAdmin(ReadOnlyModelAdmin[ApiCallLog]):
    """Every CFBD request the client sent. Rows are history, so they are read-only."""

    # Old rows can be deleted by hand, though they still count toward the quota.
    allow_delete = True
    date_hierarchy = "requested_at"
    list_display = (
        "requested_at",
        "endpoint",
        "params_text",
        "status_code",
        "outcome",
        "attempt",
        "duration_ms",
        "response_bytes",
        "sync_run",
    )
    list_filter = ("outcome", "status_code", "endpoint")
    list_select_related = ("sync_run",)
    search_fields = ("endpoint", "error")
    raw_id_fields = ("sync_run",)
    fields = (
        "requested_at",
        "endpoint",
        "params_pretty",
        "status_code",
        "outcome",
        "attempt",
        "duration_ms",
        "response_bytes",
        "error",
        "sync_run",
        "response_link",
    )
    readonly_fields = ("params_pretty", "response_link")

    @admin.display(description="Params")
    def params_text(self, obj: ApiCallLog) -> str:
        """Return the query params on one line."""
        return api_call_preview.format_params(obj.params)

    @admin.display(description="Params")
    def params_pretty(self, obj: ApiCallLog) -> SafeString:
        """Return the query params as indented JSON."""
        return format_html(
            "<pre>{}</pre>", json.dumps(obj.params, indent=2, sort_keys=True)
        )

    @admin.display(description="Response")
    def response_link(self, obj: ApiCallLog) -> str | SafeString:
        """Link to the archived response, or say none was kept."""
        archived = getattr(obj, "raw_response", None)
        if archived is None:
            return "None kept (only successful calls are archived)"
        return format_html(
            '<a href="{}">View the archived response</a>',
            reverse("admin:stats_rawresponse_change", args=[archived.pk]),
        )
