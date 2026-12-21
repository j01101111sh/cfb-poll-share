"""Admin for WorkerHeartbeat."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from core.models import WorkerHeartbeat


@admin.register(WorkerHeartbeat)
class WorkerHeartbeatAdmin(ReadOnlyModelAdmin[WorkerHeartbeat]):
    """Browse WorkerHeartbeat rows in the admin."""

    allow_delete = True

    list_display = ("id", "worker_id", "last_run_at")
    search_fields = ("worker_id",)
