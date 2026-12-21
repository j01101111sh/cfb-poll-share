"""Admin for NotificationPreference."""

from django.contrib import admin

from accounts.models import NotificationPreference
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(ReadOnlyModelAdmin[NotificationPreference]):
    """Browse NotificationPreference rows in the admin."""

    allow_delete = True

    list_display = ("id", "user", "kind", "enabled")
    list_filter = ("kind", "enabled")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
