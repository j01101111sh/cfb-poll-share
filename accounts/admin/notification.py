"""Admin for Notification."""

from django.contrib import admin

from accounts.models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin[Notification]):
    """Browse Notification rows in the admin."""

    list_display = ("id", "recipient", "kind", "title", "link", "dedupe_key")
    list_filter = ("kind",)
    search_fields = ("title", "link")
    list_select_related = ("recipient",)
    raw_id_fields = ("recipient",)
