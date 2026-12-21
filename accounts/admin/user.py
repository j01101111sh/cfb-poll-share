"""Admin registration for the custom user model."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from accounts.admin.activation_actions import deactivate, reactivate
from accounts.admin.reset_link_action import create_reset_link
from accounts.models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """Django's user admin, plus the display name and who invited the user."""

    writable_reason = "Staff manage accounts: flags, groups, display name."
    fieldsets = (
        *(DjangoUserAdmin.fieldsets or ()),
        ("Membership", {"fields": ("display_name", "time_zone", "invited_by")}),
    )
    add_fieldsets = (
        *DjangoUserAdmin.add_fieldsets,
        ("Membership", {"fields": ("display_name",)}),
    )
    list_display = (
        "username",
        "display_name",
        "email",
        "is_staff",
        "is_active",
        "date_joined",
    )
    actions = (create_reset_link, deactivate, reactivate)  # ty: ignore[invalid-assignment]  # stubs type admin actions with an unbound Self
    search_fields = ("username", "display_name", "email")
    # A raw id input instead of a dropdown, so the change form stays fast however
    # many members there are.
    raw_id_fields = ("invited_by",)
