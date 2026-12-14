"""Admin for PlayoffField."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import PlayoffField


@admin.register(PlayoffField)
class PlayoffFieldAdmin(ReadOnlyModelAdmin[PlayoffField]):
    """Browse PlayoffField rows in the admin."""

    list_display = (
        "id",
        "season",
        "format_slug",
        "lock_at",
        "created_at",
        "updated_at",
    )
    list_select_related = ("season",)
    raw_id_fields = ("season",)
