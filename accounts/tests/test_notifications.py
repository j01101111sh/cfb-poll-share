"""Tests for sending notifications and running the inbox."""

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import Notification, NotificationKind, NotificationPreference
from accounts.services import notification_preferences, notifications
from accounts.tests.factories import NotificationFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_notify_stores_an_unread_notification() -> None:
    """A notification lands in the recipient's inbox, unread."""
    user = UserFactory.create()
    sent = notifications.notify(
        user, NotificationKind.FORUM_REPLY, title="Hi", body="Body", link="/forum/"
    )
    assert sent is not None
    assert sent.read_at is None
    assert notifications.unread_count(user) == 1


def test_notify_skips_an_inactive_account() -> None:
    """Nobody is notified on an account that was deactivated."""
    user = UserFactory.create(is_active=False)
    assert notifications.notify(user, NotificationKind.FORUM_REPLY, title="x") is None
    assert Notification.objects.count() == 0


def test_staff_only_kinds_never_reach_other_members() -> None:
    """A staff-only kind is dropped for a member who is not staff."""
    member = UserFactory.create()
    staff = UserFactory.create(staff=True)
    assert notifications.notify(member, NotificationKind.SYNC_FAILED, title="x") is None
    assert notifications.notify(staff, NotificationKind.SYNC_FAILED, title="x")


def test_a_kind_turned_off_is_not_sent() -> None:
    """A member who switched a kind off does not get it; others still arrive."""
    user = UserFactory.create()
    NotificationPreference.objects.create(
        user=user, kind=NotificationKind.FORUM_REPLY, enabled=False
    )
    assert notifications.notify(user, NotificationKind.FORUM_REPLY, title="x") is None
    assert notifications.notify(user, NotificationKind.MODEL_COMMENT, title="x")


def test_a_dedupe_key_tells_a_member_once() -> None:
    """The same key for the same member is stored once, another member gets theirs."""
    first, second = UserFactory.create_batch(2, staff=True)
    for _ in range(2):
        notifications.notify(
            first, NotificationKind.QUOTA_WARNING, title="x", dedupe_key="k"
        )
    notifications.notify(
        second, NotificationKind.QUOTA_WARNING, title="x", dedupe_key="k"
    )
    assert Notification.objects.filter(recipient=first).count() == 1
    assert Notification.objects.filter(recipient=second).count() == 1


@pytest.mark.parametrize(
    "link", ["https://evil.example/", "//evil.example/x", "javascript:alert(1)"]
)
def test_only_a_path_on_this_site_is_kept_as_a_link(link: str) -> None:
    """Anything but a local path is stored as no link at all."""
    user = UserFactory.create()
    sent = notifications.notify(
        user, NotificationKind.FORUM_REPLY, title="x", link=link
    )
    assert sent is not None
    assert sent.link == ""


def test_notify_staff_reaches_active_staff_except_the_actor() -> None:
    """Every active staff member is told, except the one who caused it."""
    actor = UserFactory.create(staff=True)
    other = UserFactory.create(staff=True)
    UserFactory.create(staff=True, is_active=False)
    UserFactory.create()
    sent = notifications.notify_staff(
        NotificationKind.FORUM_REPORT, title="x", exclude=actor
    )
    assert sent == 1
    assert Notification.objects.get().recipient == other


def test_a_member_only_touches_their_own_notifications() -> None:
    """Marking read or deleting another member's notification does nothing."""
    mine = NotificationFactory.create()
    theirs = NotificationFactory.create()
    assert notifications.mark_read(mine.recipient, theirs.pk) is None
    assert notifications.delete_notification(mine.recipient, theirs.pk) is False
    theirs.refresh_from_db()
    assert theirs.read_at is None


def test_mark_read_and_mark_all_read() -> None:
    """Read marks stick, and mark-all clears the unread count."""
    user = UserFactory.create()
    first, _ = NotificationFactory.create_batch(2, recipient=user)
    assert notifications.mark_read(user, first.pk) is not None
    assert notifications.unread_count(user) == 1
    assert notifications.mark_all_read(user) == 1
    assert notifications.unread_count(user) == 0


def test_prune_keeps_unread_and_recent_ones() -> None:
    """Only read notifications past the retention are deleted."""
    now = timezone.now()
    old = now - timedelta(days=100)
    old_read = NotificationFactory.create(read_at=old)
    old_unread = NotificationFactory.create()
    recent_read = NotificationFactory.create(read_at=now)
    Notification.objects.filter(pk__in=[old_read.pk, old_unread.pk]).update(
        created_at=old
    )
    assert notifications.prune_old(90) == 1
    remaining = set(Notification.objects.values_list("pk", flat=True))
    assert remaining == {old_unread.pk, recent_read.pk}


def test_preferences_list_only_the_kinds_a_member_can_get() -> None:
    """Staff-only kinds appear for staff and are hidden from everyone else."""
    member_kinds = {
        c.kind for c in notification_preferences.choices_for(UserFactory.create())
    }
    staff_kinds = {
        c.kind
        for c in notification_preferences.choices_for(UserFactory.create(staff=True))
    }
    assert NotificationKind.SYNC_FAILED not in member_kinds
    assert NotificationKind.SYNC_FAILED in staff_kinds


def test_save_choices_ignores_kinds_the_member_cannot_get() -> None:
    """A posted staff-only kind makes no row for a regular member."""
    user = UserFactory.create()
    notification_preferences.save_choices(
        user, {NotificationKind.FORUM_REPLY, NotificationKind.SYNC_FAILED}
    )
    assert not NotificationPreference.objects.filter(
        user=user, kind=NotificationKind.SYNC_FAILED
    ).exists()
    off = NotificationPreference.objects.filter(user=user, enabled=False)
    assert NotificationKind.FORUM_REPLY not in {p.kind for p in off}
    assert NotificationKind.MODEL_COMMENT in {p.kind for p in off}
