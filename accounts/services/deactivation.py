"""Let staff switch accounts off and on without deleting anything."""

import logging
from collections.abc import Iterable

from django.core.exceptions import PermissionDenied

from accounts.models import User

logger = logging.getLogger(__name__)


def deactivate_users(actor: User, users: Iterable[User]) -> int:
    """Deactivate ``users`` and return how many changed.

    A deactivated account cannot sign in and its existing sessions stop
    working, but the user and everything they own are kept. Staff cannot
    deactivate themselves, and only superusers can deactivate a superuser.
    """
    targets = [user for user in users if user.is_active]
    for target in targets:
        if target.pk == actor.pk:
            raise PermissionDenied("You cannot deactivate your own account.")
        if target.is_superuser and not actor.is_superuser:
            raise PermissionDenied("Only a superuser can deactivate a superuser.")
    for target in targets:
        User.objects.filter(pk=target.pk).update(is_active=False)
        logger.info("Account deactivated: user_id=%s by=%s", target.pk, actor.pk)
    return len(targets)


def reactivate_users(actor: User, users: Iterable[User]) -> int:
    """Reactivate ``users`` and return how many changed."""
    targets = [user for user in users if not user.is_active]
    for target in targets:
        if target.is_superuser and not actor.is_superuser:
            raise PermissionDenied("Only a superuser can reactivate a superuser.")
    for target in targets:
        User.objects.filter(pk=target.pk).update(is_active=True)
        logger.info("Account reactivated: user_id=%s by=%s", target.pk, actor.pk)
    return len(targets)
