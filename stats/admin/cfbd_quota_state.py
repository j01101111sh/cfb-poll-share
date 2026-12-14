"""Admin for CfbdQuotaState."""

from django.contrib import admin

from stats.models import CfbdQuotaState


@admin.register(CfbdQuotaState)
class CfbdQuotaStateAdmin(admin.ModelAdmin[CfbdQuotaState]):
    """Browse CfbdQuotaState rows in the admin."""

    list_display = ("id", "exhausted_until", "marked_at")
