"""Admin for WebhookDelivery."""

from django.contrib import admin

from accounts.models import WebhookDelivery
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(ReadOnlyModelAdmin[WebhookDelivery]):
    """Browse WebhookDelivery rows in the admin."""

    list_display = ("id", "endpoint", "event", "title", "link", "dedupe_key")
    list_filter = ("event", "status")
    search_fields = ("title", "link")
    list_select_related = ("endpoint",)
    raw_id_fields = ("endpoint",)
