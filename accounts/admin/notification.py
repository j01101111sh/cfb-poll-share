"""Admin for Notification."""

from django.contrib import admin

from accounts.models import Notification
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(Notification)
class NotificationAdmin(ReadOnlyModelAdmin[Notification]):
    """Browse Notification rows in the admin."""

    allow_delete = True

    list_display = ("id", "recipient", "kind", "title", "link", "dedupe_key")
    list_filter = ("kind",)
    search_fields = ("title", "link")
    list_select_related = ("recipient",)
    raw_id_fields = ("recipient",)
