"""Member reports of posts, and staff handling of them."""

import logging

from django.db.models import QuerySet
from django.urls import reverse
from django.utils import timezone

from accounts.models import NotificationKind, User
from accounts.services.notifications import notify_staff
from forum.models import Post, PostReport
from forum.services import access

logger = logging.getLogger(__name__)


class CannotReportError(Exception):
    """The post cannot be reported by this member; the message is safe to show."""


def report_post(
    user: User, post: Post, *, reason: str, details: str = ""
) -> PostReport:
    """Record ``user``'s report of ``post``, replacing an earlier one of theirs.

    Raises:
        CannotReportError: If the member cannot open the thread, or wrote the post.
    """
    if not access.can_view_thread(user, post.thread):
        raise CannotReportError("That post is not available.")
    if post.author_id == user.pk:
        raise CannotReportError("You cannot report your own post.")
    report, _ = PostReport.objects.update_or_create(
        post=post,
        reporter=user,
        defaults={
            "reason": reason,
            "details": details.strip(),
            "resolved_at": None,
            "resolved_by": None,
        },
    )
    logger.info("Forum post reported: post=%s by=%s", post.pk, user.pk)
    notify_staff(
        NotificationKind.FORUM_REPORT,
        title=f"{user.public_name} reported a forum post",
        body=f'In "{post.thread.title}": {report.get_reason_display()}',
        link=reverse("forum:reports"),
        exclude=user,
    )
    return report


def open_reports(actor: User) -> QuerySet[PostReport]:
    """Return the reports staff have not handled, oldest first."""
    access.require_moderator(actor)
    return PostReport.objects.filter(resolved_at__isnull=True).select_related(
        "post", "post__thread", "post__author", "reporter"
    )


def dismiss_report(actor: User, report: PostReport) -> None:
    """Mark ``report`` handled without touching the post."""
    access.require_moderator(actor)
    PostReport.objects.filter(pk=report.pk).update(
        resolved_at=timezone.now(), resolved_by=actor
    )
    logger.info("Forum report dismissed: report=%s by=%s", report.pk, actor.pk)
