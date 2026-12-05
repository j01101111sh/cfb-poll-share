"""Issue and redeem single-use password reset links."""

import hmac
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import PasswordResetLink, User

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuedLink:
    """A freshly issued link. ``url`` is the only copy of the token."""

    link: PasswordResetLink
    url: str


def hash_token(token: str) -> str:
    """Return the keyed digest that stands in for ``token`` in the database.

    The token is 256 random bits from ``secrets``, not a user-chosen password,
    so a fast hash is safe. HMAC-SHA256 keyed with ``SECRET_KEY`` also means a
    leaked database cannot be used to check guesses offline. Rotating the key
    invalidates outstanding links, which expire quickly anyway.
    """
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, token.encode(), "sha256").hexdigest()


def issue_reset_link(user: User, *, created_by: User | None = None) -> IssuedLink:
    """Create a reset link for ``user`` and return it with its URL.

    Any unused link the user already had is deleted, so only the newest works.
    The token comes from ``secrets`` and is never stored or logged; only its
    hash is saved.
    """
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    with transaction.atomic():
        PasswordResetLink.objects.filter(user=user, used_at__isnull=True).delete()
        link = PasswordResetLink.objects.create(
            user=user,
            created_by=created_by,
            token_hash=hash_token(token),
            expires_at=now + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT),
        )
    path = reverse("accounts:reset-confirm", kwargs={"token": token})
    logger.info(
        "Password reset link issued: user_id=%s issued_by=%s",
        user.pk,
        created_by.pk if created_by else "self-service",
    )
    return IssuedLink(link=link, url=settings.APP_BASE_URL.rstrip("/") + path)


def issue_link_as_staff(actor: User, target: User) -> IssuedLink:
    """Issue a reset link for ``target`` on behalf of staff member ``actor``.

    Raises:
        PermissionDenied: If ``actor`` may not change users, or ``target`` is
            a superuser and ``actor`` is not.
    """
    if not (
        actor.is_active and actor.is_staff and actor.has_perm("accounts.change_user")
    ):
        logger.warning("Reset link refused: actor_id=%s lacks permission", actor.pk)
        raise PermissionDenied("You may not create password reset links.")
    if target.is_superuser and not actor.is_superuser:
        logger.warning(
            "Reset link refused: actor_id=%s is not a superuser, target_id=%s is",
            actor.pk,
            target.pk,
        )
        raise PermissionDenied("Only a superuser may reset a superuser's password.")
    return issue_reset_link(target, created_by=actor)


def find_usable_link(token: str) -> PasswordResetLink | None:
    """Return the unused, unexpired link for ``token``, or ``None``.

    A wrong, used and expired token are indistinguishable to the caller.
    """
    link = (
        PasswordResetLink.objects.select_related("user")
        .filter(token_hash=hash_token(token))
        .first()
    )
    if link is None or not link.is_usable(timezone.now()) or not link.user.is_active:
        return None
    return link


def redeem_link(token: str, apply: Callable[[User], None]) -> bool:
    """Run ``apply(user)`` and spend the link, as one step that works once.

    The link row is locked, so two requests with the same token cannot both
    succeed. If ``apply`` raises, the link stays usable.

    Returns:
        ``True`` if the link was usable and has now been spent.
    """
    with transaction.atomic():
        link = (
            PasswordResetLink.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(token_hash=hash_token(token))
            .first()
        )
        if (
            link is None
            or not link.is_usable(timezone.now())
            or not link.user.is_active
        ):
            return False
        apply(link.user)
        link.used_at = timezone.now()
        link.save(update_fields=["used_at"])
    logger.info("Password reset link used: user_id=%s", link.user.pk)
    return True
