"""A member notification for the developer's own admin account.

The first admin is made from the environment or the setup screen, not by the
seed, so this notifies whichever superusers exist when the seed runs.
"""

import logging

from django.urls import reverse

from accounts.models import NotificationKind, User
from accounts.services.notifications import notify
from core.services.dev_community.users import AVA
from forum.models import Post

logger = logging.getLogger(__name__)

DEDUPE_KEY = "dev-seed:admin-reply"


def seed_admin_notifications(users: dict[str, User]) -> int:
    """Put one forum-reply notification in each admin's inbox; return the admins.

    The dedupe key keeps a rerun from adding a second one. Like any
    notification, it is skipped if the admin turned that kind off.
    """
    admins = list(User.objects.filter(is_superuser=True, is_active=True))
    post = (
        Post.objects.filter(author=users[AVA]).select_related("thread").order_by("pk")
    ).first()
    if post is None:
        logger.warning("No demo forum post; admins get no demo notification")
        return len(admins)
    link = f"{reverse('forum:thread', args=[post.thread.slug])}#post-{post.pk}"
    for admin in admins:
        notify(
            admin,
            NotificationKind.FORUM_REPLY,
            title=f'{users[AVA].public_name} replied to "{post.thread.title}"',
            body=post.body[:200],
            link=link,
            dedupe_key=DEDUPE_KEY,
        )
    return len(admins)
