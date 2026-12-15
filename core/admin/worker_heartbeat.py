"""Admin for WorkerHeartbeat."""

from django.contrib import admin

from core.models import WorkerHeartbeat


@admin.register(WorkerHeartbeat)
class WorkerHeartbeatAdmin(admin.ModelAdmin[WorkerHeartbeat]):
    """Browse WorkerHeartbeat rows in the admin."""

    list_display = ("id", "worker_id", "last_run_at")
    search_fields = ("worker_id",)
