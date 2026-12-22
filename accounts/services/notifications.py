"""Send notifications and run a member's inbox.

Emitters call :func:`notify` (or :func:`notify_staff`) and never touch delivery.
Today the only channel is the in-app inbox; staff-only kinds are also sent to
the webhook endpoints staff configured (``webhooks.dispatch``), so no emitter
changes for a new channel.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Count, Max, Q, QuerySet
from django.utils import timezone

from accounts.models import (
    STAFF_ONLY_KINDS,
    Notification,
    NotificationKind,
    NotificationPreference,
    User,
    WebhookEvent,
)
from accounts.services.webhooks import dispatch
from core.services.features import is_enabled as feature_enabled

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH: Final = 200
MAX_BODY_LENGTH: Final = 2000


def kind_allowed(user: User, kind: str) -> bool:
    """Return whether ``user`` may be sent ``kind`` at all (staff-only kinds)."""
    return user.is_staff or kind not in STAFF_ONLY_KINDS


def is_enabled(user: User, kind: str) -> bool:
    """Return whether ``user`` wants ``kind``; on unless they turned it off."""
    return not NotificationPreference.objects.filter(
        user=user, kind=kind, enabled=False
    ).exists()


def _safe_link(link: str) -> str:
    """Keep only a path on this site; anything else becomes no link."""
    if link.startswith("/") and not link.startswith("//") and len(link) <= 200:
        return link
    return ""


def notify(
    user: User,
    kind: NotificationKind,
    *,
    title: str,
    body: str = "",
    link: str = "",
    dedupe_key: str = "",
) -> Notification | None:
    """Put a notification in ``user``'s inbox, unless they should not get it.

    Nothing is sent to an inactive account, to a non-staff member for a
    staff-only kind, or for a kind the member turned off. With a ``dedupe_key``
    a member is told about the same thing once. Nothing is stored while the
    notifications feature is switched off. A failure to store is logged and
    returns ``None``, so a notification can never break the action that caused it.
    """
    if not feature_enabled("notifications"):
        return None
    if not user.is_active or not kind_allowed(user, kind) or not is_enabled(user, kind):
        return None
    try:
        with transaction.atomic():
            return Notification.objects.create(
                recipient=user,
                kind=kind,
                title=title[:MAX_TITLE_LENGTH],
                body=body[:MAX_BODY_LENGTH],
                link=_safe_link(link),
                dedupe_key=dedupe_key[:100],
            )
    except IntegrityError:
        # The unique constraint on (recipient, dedupe_key): already told.
        return None
    except DatabaseError:
        logger.exception("Could not store a %s notification for user %s", kind, user.pk)
        return None


def notify_staff(
    kind: NotificationKind,
    *,
    title: str,
    body: str = "",
    link: str = "",
    dedupe_key: str = "",
    exclude: User | None = None,
) -> int:
    """Notify every active staff member (except ``exclude``); return how many.

    The same message goes to the webhook endpoints subscribed to the kind, once,
    whatever staff chose for their own inbox.
    """
    if kind.value in WebhookEvent.values:
        dispatch(
            WebhookEvent(kind.value),
            title=title,
            body=body,
            link=link,
            dedupe_key=dedupe_key,
        )
    sent = 0
    staff = User.objects.filter(is_active=True, is_staff=True)
    if exclude is not None:
        staff = staff.exclude(pk=exclude.pk)
    for member in staff:
        if notify(
            member, kind, title=title, body=body, link=link, dedupe_key=dedupe_key
        ):
            sent += 1
    return sent


class InboxFilter(StrEnum):
    """Which part of the inbox to show."""

    ALL = "all"
    MEMBER = "member"
    STAFF = "staff"

    @classmethod
    def parse(cls, value: str | None) -> InboxFilter:
        """Read a query string value; anything unknown shows everything."""
        return next((choice for choice in cls if choice == value), cls.ALL)


@dataclass(frozen=True)
class InboxSummary:
    """How many notifications a member has, and the newest one's id."""

    total: int
    staff: int
    newest_pk: int

    @property
    def member(self) -> int:
        """Return how many are not staff alerts."""
        return self.total - self.staff


def inbox(user: User, show: InboxFilter = InboxFilter.ALL) -> QuerySet[Notification]:
    """Return ``user``'s own notifications, newest first."""
    notifications = Notification.objects.filter(recipient=user)
    if show is InboxFilter.STAFF:
        return notifications.filter(kind__in=STAFF_ONLY_KINDS)
    if show is InboxFilter.MEMBER:
        return notifications.exclude(kind__in=STAFF_ONLY_KINDS)
    return notifications


def inbox_summary(user: User) -> InboxSummary:
    """Count ``user``'s notifications, in one query."""
    counts = inbox(user).aggregate(
        total=Count("pk"),
        staff=Count("pk", filter=Q(kind__in=STAFF_ONLY_KINDS)),
        newest_pk=Max("pk"),
    )
    return InboxSummary(counts["total"], counts["staff"], counts["newest_pk"] or 0)


def unread_count(user: User) -> int:
    """Return how many of ``user``'s notifications are unread."""
    return inbox(user).filter(read_at__isnull=True).count()


def mark_read(user: User, pk: int) -> Notification | None:
    """Mark one of ``user``'s notifications read and return it.

    Returns ``None`` when it is not theirs or does not exist, so one member can
    never learn about another's notifications.
    """
    notification = inbox(user).filter(pk=pk).first()
    if notification is not None and notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    return notification


def mark_all_read(user: User) -> int:
    """Mark every unread notification of ``user`` read; return how many."""
    return inbox(user).filter(read_at__isnull=True).update(read_at=timezone.now())


def delete_notification(user: User, pk: int) -> bool:
    """Delete one of ``user``'s notifications; return whether it existed."""
    deleted, _ = inbox(user).filter(pk=pk).delete()
    return deleted > 0


def delete_all(user: User, *, up_to: int, show: InboxFilter) -> int:
    """Delete the part of ``user``'s inbox that ``show`` lists; return how many.

    ``up_to`` is the newest one the member saw when they confirmed, so anything
    that arrived afterwards is kept.
    """
    deleted, _ = inbox(user, show).filter(pk__lte=up_to).delete()
    return deleted


def prune_old(days: int, *, now: datetime | None = None) -> int:
    """Delete read notifications older than ``days``; return how many.

    Unread ones are kept however old they are.
    """
    cutoff = (now or timezone.now()) - timedelta(days=days)
    deleted, _ = Notification.objects.filter(
        read_at__isnull=False, created_at__lt=cutoff
    ).delete()
    return deleted
