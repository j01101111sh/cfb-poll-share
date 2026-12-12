"""Tests for posting, moderation and reports."""

import pytest
from django.core.exceptions import PermissionDenied

from accounts.models import Notification, NotificationKind
from accounts.tests.factories import UserFactory
from forum.models import Post, PostReport, ReportReason, Thread
from forum.services import moderation
from forum.services.posting import (
    PostingNotAllowedError,
    create_reply,
    create_thread,
)
from forum.services.reports import (
    CannotReportError,
    dismiss_report,
    open_reports,
    report_post,
)
from forum.tests.factories import CategoryFactory, PostFactory, ThreadFactory

pytestmark = pytest.mark.django_db


def test_create_thread_makes_opening_post() -> None:
    """A thread is created with its first post, stripped of padding."""
    user = UserFactory.create()
    thread = create_thread(user, CategoryFactory.create(), title=" Hi ", body=" Hello ")
    assert thread.title == "Hi"
    assert list(thread.posts.values_list("body", flat=True)) == ["Hello"]


def test_reply_bumps_activity_and_respects_lock() -> None:
    """A reply moves the thread's last activity; a locked thread refuses it."""
    thread = ThreadFactory.create()
    before = thread.last_post_at
    post = create_reply(UserFactory.create(), thread, body="Yes")
    thread.refresh_from_db()
    assert thread.last_post_at == post.created_at > before
    thread.is_locked = True
    with pytest.raises(PostingNotAllowedError):
        create_reply(UserFactory.create(), thread, body="No")


def test_staff_actions_need_staff() -> None:
    """Every moderation function rejects ordinary members."""
    thread = ThreadFactory.create()
    post = PostFactory.create(thread=thread)
    member = UserFactory.create()
    for call in (
        lambda: moderation.set_thread_locked(member, thread, locked=True),
        lambda: moderation.set_thread_hidden(member, thread, hidden=True),
        lambda: moderation.delete_thread(member, thread),
        lambda: moderation.set_post_hidden(member, post, hidden=True),
        lambda: moderation.delete_post(member, post),
    ):
        with pytest.raises(PermissionDenied):
            call()
    assert Thread.objects.filter(
        pk=thread.pk, is_locked=False, is_hidden=False
    ).exists()


def test_lock_hide_and_delete_thread() -> None:
    """Staff can lock, hide, unhide and delete a thread."""
    staff = UserFactory.create(staff=True)
    thread = ThreadFactory.create()
    PostFactory.create(thread=thread)
    moderation.set_thread_locked(staff, thread, locked=True)
    moderation.set_thread_hidden(staff, thread, hidden=True)
    thread.refresh_from_db()
    assert thread.is_locked
    assert thread.is_hidden
    moderation.set_thread_hidden(staff, thread, hidden=False)
    moderation.delete_thread(staff, thread)
    assert not Thread.objects.filter(pk=thread.pk).exists()
    assert not Post.objects.exists()


def test_delete_reply_recomputes_activity_but_not_opening_post() -> None:
    """Deleting a reply rewinds the thread's activity; the opening post stays."""
    staff = UserFactory.create(staff=True)
    thread = ThreadFactory.create()
    opening = PostFactory.create(thread=thread)
    reply = PostFactory.create(thread=thread)
    moderation.delete_post(staff, reply)
    thread.refresh_from_db()
    assert thread.last_post_at == opening.created_at
    with pytest.raises(moderation.CannotDeleteOpeningPostError):
        moderation.delete_post(staff, opening)


def test_report_flow() -> None:
    """A report is idempotent per member, refused for own posts, and queued."""
    author, reporter, staff = (
        UserFactory.create(),
        UserFactory.create(),
        UserFactory.create(staff=True),
    )
    post = PostFactory.create(author=author)
    with pytest.raises(CannotReportError):
        report_post(author, post, reason=ReportReason.SPAM)
    report_post(reporter, post, reason=ReportReason.SPAM)
    report_post(reporter, post, reason=ReportReason.ABUSE, details=" rude ")
    assert PostReport.objects.count() == 1
    assert PostReport.objects.get().details == "rude"
    assert list(open_reports(staff)) == list(PostReport.objects.all())
    with pytest.raises(PermissionDenied):
        open_reports(reporter)
    dismiss_report(staff, PostReport.objects.get())
    assert not open_reports(staff).exists()


def test_report_on_hidden_thread_refused_for_member() -> None:
    """A member cannot report (or probe) a post in a thread they cannot open."""
    post = PostFactory.create(thread=ThreadFactory.create(is_hidden=True))
    with pytest.raises(CannotReportError):
        report_post(UserFactory.create(), post, reason=ReportReason.OTHER)


def test_hiding_post_settles_reports() -> None:
    """Hiding a post resolves its open reports."""
    staff = UserFactory.create(staff=True)
    post = PostFactory.create()
    report_post(UserFactory.create(), post, reason=ReportReason.SPAM)
    moderation.set_post_hidden(staff, post, hidden=True)
    assert not open_reports(staff).exists()


def test_deleting_an_author_keeps_their_posts() -> None:
    """Posts and threads survive the author's account deletion."""
    author = UserFactory.create()
    post = PostFactory.create(author=author, thread=ThreadFactory.create(author=author))
    author.delete()
    post.refresh_from_db()
    assert post.author is None
    assert post.thread.author is None


def test_a_reply_notifies_the_thread_author_but_not_themselves() -> None:
    """The author hears about a reply from someone else, not about their own."""
    thread = ThreadFactory.create()
    assert thread.author is not None
    create_reply(thread.author, thread, body="Self reply")
    assert Notification.objects.count() == 0
    replier = UserFactory.create()
    post = create_reply(replier, thread, body="Good point")
    note = Notification.objects.get()
    assert note.recipient == thread.author
    assert note.kind == NotificationKind.FORUM_REPLY
    assert note.link.endswith(f"#post-{post.pk}")


def test_a_report_notifies_staff_but_not_the_reporter() -> None:
    """Every other staff member is told; the reporter is not."""
    staff = UserFactory.create(staff=True)
    reporter = UserFactory.create(staff=True)
    post = PostFactory.create()
    report_post(reporter, post, reason=ReportReason.SPAM)
    note = Notification.objects.get()
    assert (note.recipient, note.kind) == (staff, NotificationKind.FORUM_REPORT)
