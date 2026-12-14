"""Admin for NotificationPreference."""

from django.contrib import admin

from accounts.models import NotificationPreference


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin[NotificationPreference]):
    """Browse NotificationPreference rows in the admin."""

    list_display = ("id", "user", "kind", "enabled")
    list_filter = ("kind", "enabled")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
