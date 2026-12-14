"""Admin for MissedLock."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import MissedLock


@admin.register(MissedLock)
class MissedLockAdmin(ReadOnlyModelAdmin[MissedLock]):
    """Browse MissedLock rows in the admin."""

    list_display = ("id", "model", "game", "deadline", "detected_at")
    list_select_related = ("model", "game")
    raw_id_fields = ("model", "game")
