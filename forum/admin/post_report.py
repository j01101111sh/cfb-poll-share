"""Admin for PostReport."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from forum.models import PostReport


@admin.register(PostReport)
class PostReportAdmin(ReadOnlyModelAdmin[PostReport]):
    """Browse PostReport rows in the admin."""

    allow_delete = True

    list_display = (
        "id",
        "post",
        "reporter",
        "reason",
        "details",
        "created_at",
        "resolved_at",
    )
    list_filter = ("reason",)
    search_fields = ("details",)
    list_select_related = ("post", "reporter")
    raw_id_fields = ("post", "reporter", "resolved_by")
