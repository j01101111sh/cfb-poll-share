"""Admin for stored response bodies; the compressed bytes are never listed."""

from typing import override

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import RawBody
from stats.services import api_call_preview


@admin.register(RawBody)
class RawBodyAdmin(ReadOnlyModelAdmin[RawBody]):
    """Distinct bodies, shared by every response that came back identical."""

    list_display = ("sha_short", "raw_bytes", "created_at")
    search_fields = ("sha256",)
    fields = ("sha256", "raw_bytes", "created_at", "decoded")
    readonly_fields = ("decoded",)

    @override
    def get_queryset(self, request: HttpRequest) -> QuerySet[RawBody]:
        """Leave the compressed bytes out of queries; ``decoded`` reads them once."""
        return super().get_queryset(request).defer("body_gz")

    @admin.display(description="SHA-256", ordering="sha256")
    def sha_short(self, obj: RawBody) -> str:
        """Return the start of the hash."""
        return obj.sha256[:16]

    @admin.display(description="Decoded body")
    def decoded(self, obj: RawBody) -> SafeString:
        """Return the body decoded and pretty-printed, cut at the preview limit."""
        preview = api_call_preview.preview_body_bytes(obj)
        return format_html("<pre>{}</pre>", preview.text)
