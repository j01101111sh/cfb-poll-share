"""Admin for Invite."""

from django.contrib import admin

from accounts.models import Invite
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(Invite)
class InviteAdmin(ReadOnlyModelAdmin[Invite]):
    """Browse Invite rows in the admin."""

    list_display = (
        "id",
        "created_by",
        "max_uses",
        "use_count",
        "created_at",
        "expires_at",
    )
    search_fields = ("note",)
    list_select_related = ("created_by",)
    raw_id_fields = ("created_by",)
    exclude = ("token_hash",)
