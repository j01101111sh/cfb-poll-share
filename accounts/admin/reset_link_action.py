"""Admin action that makes a password reset link for one user."""

import logging

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import HttpRequest

from accounts.models import User
from accounts.services.reset_links import issue_link_as_staff

logger = logging.getLogger(__name__)


@admin.action(
    description="Create a password reset link (for one user)",
    permissions=["change"],
)
def create_reset_link(
    modeladmin: admin.ModelAdmin[User], request: HttpRequest, queryset: QuerySet[User]
) -> None:
    """Show a single-use reset link for the one selected user.

    The link is shown once, in the page's messages, and is not stored in
    readable form. Select exactly one user so a link cannot be mixed up.
    """
    if queryset.count() != 1:
        modeladmin.message_user(
            request, "Select exactly one user.", level=messages.ERROR
        )
        return
    target = queryset.get()
    actor = request.user
    assert isinstance(actor, User)  # nosec B101  # the admin only serves signed-in users
    try:
        issued = issue_link_as_staff(actor, target)
    except PermissionDenied as error:
        modeladmin.message_user(request, str(error), level=messages.ERROR)
        return
    hours = settings.PASSWORD_RESET_TIMEOUT // 3600
    modeladmin.message_user(
        request,
        f"Reset link for {target.username} (works once, expires in "
        f"{hours} hours): {issued.url}",
        level=messages.SUCCESS,
    )
