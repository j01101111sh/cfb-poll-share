"""Delete an account without touching anything other members rely on."""

import logging

from django.db import transaction

from accounts.models import User

logger = logging.getLogger(__name__)


class AccountDeletionError(Exception):
    """The account cannot be deleted; the message says why, for the member."""


def delete_account(user: User) -> None:
    """Permanently delete ``user``'s account.

    Rows that reference the user with ``SET_NULL`` (graded models, invited
    accounts) survive and show as "Former member". The last active superuser
    cannot be deleted, because nobody could then administer the site.
    """
    with transaction.atomic():
        if user.is_superuser and not (
            User.objects.select_for_update()
            .filter(is_superuser=True, is_active=True)
            .exclude(pk=user.pk)
            .exists()
        ):
            raise AccountDeletionError(
                "You are the only administrator. Make someone else a superuser "
                "before deleting this account."
            )
        user_id = user.pk
        user.delete()
    logger.info("Account deleted: user_id=%s", user_id)
