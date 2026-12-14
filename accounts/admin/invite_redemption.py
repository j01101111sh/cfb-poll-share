"""Admin for InviteRedemption."""

from django.contrib import admin

from accounts.models import InviteRedemption


@admin.register(InviteRedemption)
class InviteRedemptionAdmin(admin.ModelAdmin[InviteRedemption]):
    """Browse InviteRedemption rows in the admin."""

    list_display = ("id", "invite", "user", "redeemed_at")
    list_select_related = ("invite", "user")
    raw_id_fields = ("invite", "user")
