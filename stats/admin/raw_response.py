"""Admin for archived CFBD responses, with the decoded, pretty-printed body."""

import json
from typing import override

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import RawResponse
from stats.services import api_call_preview


@admin.register(RawResponse)
class RawResponseAdmin(ReadOnlyModelAdmin[RawResponse]):
    """One archived successful call; the stored body is shown decoded."""

    # Retention prunes these; a hand delete only loses the ability to re-derive.
    allow_delete = True
    date_hierarchy = "fetched_at"
    list_display = ("fetched_at", "endpoint", "params_text", "season", "body_size")
    list_filter = ("endpoint", "season")
    list_select_related = ("call", "body")
    search_fields = ("endpoint", "sha256")
    raw_id_fields = ("call", "body")
    fields = (
        "endpoint",
        "params_pretty",
        "season",
        "fetched_at",
        "sha256",
        "call",
        "body",
        "body_pretty",
    )
    readonly_fields = ("params_pretty", "body_pretty")

    @override
    def get_queryset(self, request: HttpRequest) -> QuerySet[RawResponse]:
        """Join the call for its params, and defer the compressed bytes of the body."""
        return (
            super()
            .get_queryset(request)
            .select_related("call", "body")
            .defer("body__body_gz")
        )

    @admin.display(description="Params")
    def params_text(self, obj: RawResponse) -> str:
        """Return the call's query params on one line."""
        return api_call_preview.format_params(obj.call.params)

    @admin.display(description="Size (bytes)", ordering="body__raw_bytes")
    def body_size(self, obj: RawResponse) -> int:
        """Return the uncompressed size of the body."""
        size = obj.body.raw_bytes
        assert isinstance(size, int)  # django-types leaves the field attribute Any
        return size

    @admin.display(description="Params")
    def params_pretty(self, obj: RawResponse) -> SafeString:
        """Return the call's query params as indented JSON."""
        return format_html(
            "<pre>{}</pre>", json.dumps(obj.call.params, indent=2, sort_keys=True)
        )

    @admin.display(description="Response body")
    def body_pretty(self, obj: RawResponse) -> SafeString:
        """Return the decoded body, indented and cut at the preview limit."""
        preview = api_call_preview.preview_body(obj)
        note = (
            format_html(
                "<p>Showing {} of {} characters.</p>",
                len(preview.text),
                preview.total_chars,
            )
            if preview.truncated
            else ""
        )
        return format_html("{}<pre>{}</pre>", note, preview.text)
