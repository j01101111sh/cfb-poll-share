"""Admin for LockSweepRun."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import LockSweepRun


@admin.register(LockSweepRun)
class LockSweepRunAdmin(ReadOnlyModelAdmin[LockSweepRun]):
    """Browse LockSweepRun rows in the admin."""

    list_display = ("id", "started_at", "finished_at", "models_swept", "picks")
