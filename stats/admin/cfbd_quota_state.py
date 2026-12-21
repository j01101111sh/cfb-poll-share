"""Admin for CfbdQuotaState."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import CfbdQuotaState


@admin.register(CfbdQuotaState)
class CfbdQuotaStateAdmin(ReadOnlyModelAdmin[CfbdQuotaState]):
    """Browse CfbdQuotaState rows in the admin."""

    allow_delete = True

    list_display = ("id", "exhausted_until", "marked_at")
