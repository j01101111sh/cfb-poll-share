"""Admin for ScheduleState."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from core.models import ScheduleState


@admin.register(ScheduleState)
class ScheduleStateAdmin(ReadOnlyModelAdmin[ScheduleState]):
    """Browse ScheduleState rows in the admin."""

    allow_delete = True

    list_display = ("id", "name", "spec", "next_run_at", "last_enqueued_at")
    search_fields = ("name", "spec")
