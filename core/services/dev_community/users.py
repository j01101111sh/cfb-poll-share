"""Demo accounts for the dev community seed.

Usernames are the stable keys: a rerun finds each account and leaves it as it
is, so a password a developer changed is never reset. The shared password is
public on purpose and the accounts exist only in dev and test databases.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth.models import Permission
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from accounts.models import (
    NotificationKind,
    NotificationPreference,
    User,
    WebhookEndpoint,
    WebhookProvider,
)
from core.services import secret_values

logger = logging.getLogger(__name__)

# The fixed dev password of every demo account (documented in docs/dev-seed.md).
DEMO_LOGIN_PHRASE = "demo-pass-2025"
STAFF = "demo-staff"
AVA = "demo-ava"
BEN = "demo-ben"
CLEO = "demo-cleo"
DAN = "demo-dan"
# Accounts are made to look this old, so forum posting guards let them post.
ACCOUNT_AGE = timedelta(days=60)


@dataclass(frozen=True, slots=True)
class DemoUser:
    """One demo account: who it is and what it is for."""

    username: str
    display_name: str
    staff: bool = False


DEMO_USERS = (
    DemoUser(STAFF, "Demo Staff", staff=True),
    DemoUser(AVA, "Ava (models)"),
    DemoUser(BEN, "Ben (rankings)"),
    DemoUser(CLEO, "Cleo (forum)"),
    DemoUser(DAN, "Dan (reader)"),
)

WEBHOOK_NAME = "Demo ntfy (disabled)"


def _make(spec: DemoUser) -> tuple[User, bool]:
    """Find or create the account for ``spec``; return it and whether it is new."""
    user = User.objects.filter(username=spec.username).first()
    if user is not None:
        return user, False
    user = User.objects.create_user(
        username=spec.username,
        email=f"{spec.username}@example.invalid",
        password=DEMO_LOGIN_PHRASE,
        display_name=spec.display_name,
        is_staff=spec.staff,
    )
    User.objects.filter(pk=user.pk).update(date_joined=timezone.now() - ACCOUNT_AGE)
    user.refresh_from_db()
    return user, True


def _grant_staff_permissions(staff: User) -> None:
    """Let the staff account manage invites, like a real moderator."""
    permission = Permission.objects.filter(
        codename="manage_invites", content_type__app_label="accounts"
    ).first()
    if permission is not None:
        staff.user_permissions.add(permission)


def _notification_settings(users: dict[str, User]) -> None:
    """Turn a couple of kinds off, so the settings page shows a mix."""
    for username, kind in (
        (AVA, NotificationKind.FORUM_REPLY),
        (BEN, NotificationKind.MODEL_GRADED),
        (STAFF, NotificationKind.SYNC_COMPLETED),
    ):
        NotificationPreference.objects.update_or_create(
            user=users[username], kind=kind, defaults={"enabled": False}
        )


def _webhook(staff: User) -> None:
    """Add one disabled webhook so the ops page lists an endpoint.

    It is disabled and points at a reserved ``.invalid`` host, so nothing is
    ever posted from a dev machine.
    """
    if WebhookEndpoint.objects.filter(name=WEBHOOK_NAME).exists():
        return
    try:
        url_encrypted = secret_values.encrypt("https://ntfy.example.invalid/demo")
    except ImproperlyConfigured:
        # Without FIELD_ENCRYPTION_KEY no secret can be stored; skip the demo hook.
        logger.warning("FIELD_ENCRYPTION_KEY is not set; no demo webhook seeded")
        return
    WebhookEndpoint.objects.create(
        name=WEBHOOK_NAME,
        provider=WebhookProvider.NTFY,
        url_encrypted=url_encrypted,
        events=[],
        enabled=False,
        created_by=staff,
    )


def seed_users() -> dict[str, User]:
    """Create the demo accounts and their settings; return them by username."""
    users: dict[str, User] = {}
    for spec in DEMO_USERS:
        users[spec.username], _ = _make(spec)
    _grant_staff_permissions(users[STAFF])
    _notification_settings(users)
    _webhook(users[STAFF])
    return users
