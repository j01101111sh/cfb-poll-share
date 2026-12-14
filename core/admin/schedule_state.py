"""Admin for ScheduleState."""

from django.contrib import admin

from core.models import ScheduleState


@admin.register(ScheduleState)
class ScheduleStateAdmin(admin.ModelAdmin[ScheduleState]):
    """Browse ScheduleState rows in the admin."""

    list_display = ("id", "name", "spec", "next_run_at", "last_enqueued_at")
    search_fields = ("name", "spec")
