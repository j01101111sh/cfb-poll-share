"""Tests for the notification inbox pages and the header bell."""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import Notification, NotificationKind, NotificationPreference
from accounts.tasks.prune_notifications import prune_notifications
from accounts.tests.factories import NotificationFactory, UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.views.notifications import PAGE_SIZE

pytestmark = pytest.mark.django_db


def _sign_in(client: Client, **traits: bool) -> Notification:
    """Sign ``client`` in as a new user and return one of their notifications."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return NotificationFactory.create(recipient=user)


def test_every_page_sends_anonymous_visitors_to_sign_in(client: Client) -> None:
    """Signed-out visitors cannot see or change any notification."""
    note = NotificationFactory.create()
    urls = [
        ("get", reverse("accounts:notifications")),
        ("get", reverse("accounts:notification-settings")),
        ("post", reverse("accounts:notifications-read-all")),
        ("post", reverse("accounts:notification-open", args=[note.pk])),
        ("post", reverse("accounts:notification-delete", args=[note.pk])),
        ("post", reverse("accounts:notifications-delete-all")),
    ]
    for method, url in urls:
        response = getattr(client, method)(url)
        assert response.status_code == 302
        assert "login" in response["Location"]
    note.refresh_from_db()
    assert note.read_at is None
    assert Notification.objects.count() == 1


def test_the_inbox_lists_only_the_members_own(client: Client) -> None:
    """Another member's notification never appears in my inbox."""
    mine = _sign_in(client)
    theirs = NotificationFactory.create(title="Private to someone else")
    response = client.get(reverse("accounts:notifications"))
    assert response.status_code == 200
    assert mine.title in response.content.decode()
    assert theirs.title not in response.content.decode()


def test_open_marks_read_and_follows_the_link(client: Client) -> None:
    """Opening goes to the notification's page and marks it read."""
    mine = _sign_in(client)
    response = client.post(reverse("accounts:notification-open", args=[mine.pk]))
    assert response.status_code == 302
    assert response["Location"] == mine.link
    mine.refresh_from_db()
    assert mine.read_at is not None


def test_a_member_cannot_open_or_delete_another_members(client: Client) -> None:
    """Another member's notification answers 404 and is left alone, even for staff."""
    _sign_in(client, staff=True)
    theirs = NotificationFactory.create()
    assert (
        client.post(reverse("accounts:notification-open", args=[theirs.pk])).status_code
        == 404
    )
    assert (
        client.post(
            reverse("accounts:notification-delete", args=[theirs.pk])
        ).status_code
        == 404
    )
    theirs.refresh_from_db()
    assert theirs.read_at is None


def test_read_all_and_delete(client: Client) -> None:
    """Mark-all-read and delete act on the member's own notifications."""
    mine = _sign_in(client)
    other = NotificationFactory.create()
    client.post(reverse("accounts:notifications-read-all"))
    mine.refresh_from_db()
    other.refresh_from_db()
    assert mine.read_at is not None
    assert other.read_at is None
    client.post(reverse("accounts:notification-delete", args=[mine.pk]))
    assert not Notification.objects.filter(pk=mine.pk).exists()


def test_get_is_not_allowed_on_actions(client: Client) -> None:
    """The actions change data, so a plain link cannot trigger them."""
    mine = _sign_in(client)
    assert (
        client.get(reverse("accounts:notification-open", args=[mine.pk])).status_code
        == 405
    )


def test_the_bell_shows_the_unread_count(client: Client) -> None:
    """A signed-in page shows the unread count in the bell's label."""
    _sign_in(client)
    page = client.get(reverse("accounts:notifications")).content.decode()
    assert "Notifications, 1 unread" in page


def test_settings_save_and_hide_staff_kinds(client: Client) -> None:
    """A member turns kinds off; staff-only kinds are not offered to them."""
    _sign_in(client)
    url = reverse("accounts:notification-settings")
    page = client.get(url).content.decode()
    assert str(NotificationKind.FORUM_REPLY.label) in page
    assert str(NotificationKind.SYNC_FAILED.label) not in page
    client.post(url, {"kinds": [NotificationKind.MODEL_COMMENT]})
    off = NotificationPreference.objects.filter(enabled=False)
    assert NotificationKind.FORUM_REPLY in {p.kind for p in off}
    assert NotificationKind.MODEL_COMMENT not in {p.kind for p in off}


def test_the_prune_task_deletes_old_read_notifications() -> None:
    """The scheduled task applies the retention setting."""
    old = NotificationFactory.create(read_at=timezone.now())
    Notification.objects.filter(pk=old.pk).update(
        created_at=timezone.now() - timedelta(days=400)
    )
    assert prune_notifications.func() == 1


@pytest.mark.parametrize("staff", [False, True])
def test_delete_all_removes_only_the_members_own(client: Client, staff: bool) -> None:
    """Read and unread go, as many as the page counted; others are untouched."""
    mine = _sign_in(client, staff=staff)
    NotificationFactory.create(recipient=mine.recipient, read_at=timezone.now())
    theirs = NotificationFactory.create()
    page = client.get(reverse("accounts:notifications"))
    assert "Delete all 2 notifications?" in page.content.decode()
    response = client.post(
        reverse("accounts:notifications-delete-all"),
        {"up_to": page.context["summary"].newest_pk, "show": "all"},
        follow=True,
    )
    assert response.redirect_chain == [(reverse("accounts:notifications"), 302)]
    body = response.content.decode()
    assert "Deleted 2 notifications." in body
    assert "You have no notifications." in body
    assert list(Notification.objects.all()) == [theirs]


def test_delete_all_keeps_what_arrived_after_the_page_loaded(client: Client) -> None:
    """Only what the member was shown a count of is deleted."""
    mine = _sign_in(client)
    later = NotificationFactory.create(recipient=mine.recipient)
    client.post(
        reverse("accounts:notifications-delete-all"), {"up_to": mine.pk, "show": "all"}
    )
    assert list(Notification.objects.all()) == [later]


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"show": "all"},
        {"show": "all", "up_to": "-1"},
        {"show": "all", "up_to": "9" * 5000},
        {"up_to": "999"},
        {"show": "staf", "up_to": "999"},
    ],
)
def test_delete_all_needs_the_confirm_form(
    client: Client, data: dict[str, str]
) -> None:
    """A post without the newest id deletes nothing."""
    _sign_in(client)
    response = client.post(reverse("accounts:notifications-delete-all"), data)
    assert response.status_code == 400
    assert Notification.objects.count() == 1


@pytest.mark.parametrize(
    ("show", "gone"),
    [("member", NotificationKind.FORUM_REPLY), ("staff", NotificationKind.SYNC_FAILED)],
)
def test_delete_all_follows_the_filter(
    client: Client, show: str, gone: NotificationKind
) -> None:
    """With a filter on, only what it lists is counted and deleted."""
    mine = _sign_in(client, staff=True)
    NotificationFactory.create(
        recipient=mine.recipient, kind=NotificationKind.SYNC_FAILED
    )
    url = reverse("accounts:notifications")
    page = client.get(url, {"show": show})
    assert f"Delete all 1 {show} notification?" in page.content.decode()
    response = client.post(
        reverse("accounts:notifications-delete-all"),
        {"up_to": page.context["summary"].newest_pk, "show": show},
        follow=True,
    )
    assert response.redirect_chain == [(f"{url}?show={show}", 302)]
    body = response.content.decode()
    assert f"You have no {show} notifications." in body
    assert "Yes, delete all" not in body
    left = Notification.objects.get()
    assert left.kind != gone


@pytest.mark.parametrize(
    ("kind", "label", "other"),
    [
        (NotificationKind.SYNC_FAILED, "Staff", "Member"),
        (NotificationKind.FORUM_REPLY, "Member", "Staff"),
    ],
)
def test_each_notification_is_labelled(
    client: Client, kind: NotificationKind, label: str, other: str
) -> None:
    """The tag follows ``STAFF_ONLY_KINDS``."""
    mine = _sign_in(client, staff=True)
    Notification.objects.filter(pk=mine.pk).update(kind=kind)
    page = client.get(reverse("accounts:notifications")).content.decode()
    assert f">{label}</span>" in page
    assert f">{other}</span>" not in page


def test_the_filter_keeps_working_on_page_two(client: Client) -> None:
    """Filtered pages link to each other, and actions come back to them."""
    mine = _sign_in(client, staff=True)
    user = mine.recipient
    staff = NotificationFactory.create_batch(
        PAGE_SIZE + 1, recipient=user, kind=NotificationKind.SYNC_FAILED
    )
    url = reverse("accounts:notifications")
    first = client.get(url, {"show": "staff"})
    assert "?show=staff&amp;page=2" in first.content.decode()
    assert first.context["filters"] == [
        ("all", "All", PAGE_SIZE + 2),
        ("member", "Member", 1),
        ("staff", "Staff", PAGE_SIZE + 1),
    ]
    second = client.get(url, {"show": "staff", "page": "2"})
    assert list(second.context["page_obj"]) == [staff[0]]
    assert list(client.get(url, {"show": "member"}).context["page_obj"]) == [mine]

    where = {"show": "staff", "page": "2"}
    opened = client.post(reverse("accounts:notifications-read-all"), where)
    assert opened["Location"] == f"{url}?show=staff&page=2"
    # Deleting the only item on page 2 lands on a page that has items.
    gone = client.post(
        reverse("accounts:notification-delete", args=[staff[0].pk]), where, follow=True
    )
    assert gone.context["page_obj"].number == 1
    assert len(gone.context["page_obj"]) == PAGE_SIZE


def test_an_empty_filter_says_so(client: Client) -> None:
    """A filter with nothing in it keeps the filter bar and names what is missing."""
    _sign_in(client)
    page = client.get(reverse("accounts:notifications"), {"show": "staff"})
    body = page.content.decode()
    assert "You have no staff notifications." in body
    assert "Filter notifications" in body
