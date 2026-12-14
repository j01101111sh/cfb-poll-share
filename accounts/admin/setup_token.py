"""Admin for SetupToken."""

from django.contrib import admin

from accounts.models import SetupToken
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(SetupToken)
class SetupTokenAdmin(ReadOnlyModelAdmin[SetupToken]):
    """Browse SetupToken rows in the admin."""

    list_display = ("id", "created_at")
    exclude = ("token",)
