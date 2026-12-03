"""Read-only admin list of issued reset links, for auditing."""

from typing import override

from django.contrib import admin
from django.http import HttpRequest

from accounts.models import PasswordResetLink


@admin.register(PasswordResetLink)
class PasswordResetLinkAdmin(admin.ModelAdmin[PasswordResetLink]):
    """Show who got a link and when. Nothing here can redeem or edit one."""

    list_display = ("user", "created_by", "created_at", "expires_at", "used_at")
    list_select_related = ("user", "created_by")
    readonly_fields = ("user", "created_by", "created_at", "expires_at", "used_at")
    exclude = ("token_hash",)

    @override
    def has_add_permission(self, request: HttpRequest) -> bool:
        """Links are only made through the user admin action or the email flow."""
        return False

    @override
    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        """Links are never edited."""
        return False
