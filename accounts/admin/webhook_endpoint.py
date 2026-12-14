"""Admin for WebhookEndpoint."""

from django.contrib import admin

from accounts.models import WebhookEndpoint
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(ReadOnlyModelAdmin[WebhookEndpoint]):
    """Browse WebhookEndpoint rows in the admin."""

    list_display = ("id", "created_by", "name", "provider", "allow_private", "enabled")
    list_filter = ("provider", "allow_private", "enabled")
    search_fields = ("name",)
    list_select_related = ("created_by",)
    raw_id_fields = ("created_by",)
    exclude = ("secret_encrypted", "url_encrypted")
