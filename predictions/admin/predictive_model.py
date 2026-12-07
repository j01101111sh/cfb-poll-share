"""Admin for predictive models: frozen fields turn read-only once locked."""

from typing import override

from django.contrib import admin
from django.http import HttpRequest

from predictions.models import PredictiveModel
from predictions.models.predictive_model import LOCKED_FIELDS


@admin.register(PredictiveModel)
class PredictiveModelAdmin(admin.ModelAdmin[PredictiveModel]):
    """List and edit models; a locked model's recipe and parameters are read-only."""

    list_display = ("slug", "name", "owner", "visibility", "first_locked_at")
    list_filter = ("visibility",)
    search_fields = ("slug", "name")
    readonly_fields = ("slug", "created_at", "first_locked_at", "config_snapshot")

    @override
    def get_readonly_fields(
        self, request: HttpRequest, obj: PredictiveModel | None = None
    ) -> tuple[str, ...]:
        """Freeze ``LOCKED_FIELDS`` too when ``obj`` is locked."""
        fields = [str(f) for f in super().get_readonly_fields(request, obj)]
        if obj is not None and obj.is_locked:
            fields += [f for f in LOCKED_FIELDS if f not in fields]
        return tuple(fields)
