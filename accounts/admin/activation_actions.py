"""Admin actions that deactivate and reactivate accounts."""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import HttpRequest

from accounts.models import User
from accounts.services.deactivation import deactivate_users, reactivate_users


@admin.action(
    description="Deactivate selected users (keeps their models)",
    permissions=["change"],
)
def deactivate(
    modeladmin: admin.ModelAdmin[User], request: HttpRequest, queryset: QuerySet[User]
) -> None:
    """Block the selected users from signing in, keeping all their data."""
    actor = request.user
    assert isinstance(actor, User)  # nosec B101  # the admin only serves signed-in users
    try:
        count = deactivate_users(actor, list(queryset))
    except PermissionDenied as error:
        modeladmin.message_user(request, str(error), level=messages.ERROR)
        return
    modeladmin.message_user(
        request, f"Deactivated {count} user(s).", level=messages.SUCCESS
    )


@admin.action(description="Reactivate selected users", permissions=["change"])
def reactivate(
    modeladmin: admin.ModelAdmin[User], request: HttpRequest, queryset: QuerySet[User]
) -> None:
    """Let the selected users sign in again."""
    actor = request.user
    assert isinstance(actor, User)  # nosec B101  # the admin only serves signed-in users
    try:
        count = reactivate_users(actor, list(queryset))
    except PermissionDenied as error:
        modeladmin.message_user(request, str(error), level=messages.ERROR)
        return
    modeladmin.message_user(
        request, f"Reactivated {count} user(s).", level=messages.SUCCESS
    )
