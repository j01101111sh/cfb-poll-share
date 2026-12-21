"""Admin for InviteRedemption."""

from django.contrib import admin

from accounts.models import InviteRedemption
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(InviteRedemption)
class InviteRedemptionAdmin(ReadOnlyModelAdmin[InviteRedemption]):
    """Browse InviteRedemption rows in the admin."""

    allow_delete = True

    list_display = ("id", "invite", "user", "redeemed_at")
    list_select_related = ("invite", "user")
    raw_id_fields = ("invite", "user")
