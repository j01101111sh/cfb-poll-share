"""Read-only admin list of issued reset links, for auditing."""

from django.contrib import admin

from accounts.models import PasswordResetLink
from core.admin.read_only import ReadOnlyModelAdmin


@admin.register(PasswordResetLink)
class PasswordResetLinkAdmin(ReadOnlyModelAdmin[PasswordResetLink]):
    """Show who got a link and when. Links are made through the user admin action."""

    allow_delete = True
    list_display = ("user", "created_by", "created_at", "expires_at", "used_at")
    list_select_related = ("user", "created_by")
    exclude = ("token_hash",)
