"""Read-side queries for the forum pages, shaped by who is asking."""

from django.db.models import Count, Q, QuerySet

from forum.models import Category, Post, Thread
from forum.services import access
from forum.services.access import Actor


def visible_threads(user: Actor) -> QuerySet[Thread]:
    """Return the threads ``user`` may open: hidden ones are for staff only."""
    if not access.can_read(user):
        return Thread.objects.none()
    threads = Thread.objects.all()
    return threads if access.is_moderator(user) else threads.filter(is_hidden=False)


def categories_with_counts(user: Actor) -> QuerySet[Category]:
    """Return categories annotated with how many threads ``user`` can see."""
    visible = Q() if access.is_moderator(user) else Q(threads__is_hidden=False)
    return Category.objects.annotate(
        thread_count=Count("threads", filter=visible, distinct=True)
    )


def category_threads(user: Actor, category: Category) -> QuerySet[Thread]:
    """Return ``category``'s visible threads with reply counts, newest first."""
    posts = Count("posts", filter=Q(posts__is_hidden=False))
    return (
        visible_threads(user)
        .filter(category=category)
        .select_related("author", "ranking", "team")
        .annotate(reply_count=posts - 1)
        .order_by("-last_post_at", "-id")
    )


def thread_posts(thread: Thread) -> QuerySet[Post]:
    """Return a thread's posts, oldest first, with authors loaded."""
    return thread.posts.select_related("author")
