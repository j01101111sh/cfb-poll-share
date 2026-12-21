"""Read-only admin for predictive models: edits fork on the site, never here."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import PredictiveModel


@admin.register(PredictiveModel)
class PredictiveModelAdmin(ReadOnlyModelAdmin[PredictiveModel]):
    """List models; creating or editing one goes through the creation service."""

    allow_delete = True
    list_display = ("slug", "name", "owner", "visibility", "first_locked_at")
    list_filter = ("visibility",)
    search_fields = ("slug", "name")
