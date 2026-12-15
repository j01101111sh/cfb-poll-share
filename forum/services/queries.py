"""Read-side queries for the forum pages, shaped by who is asking."""

from django.db.models import Count, Exists, OuterRef, Q, QuerySet

from forum.models import Category, CategoryAccess, Post, Thread
from forum.services import access
from forum.services.access import Actor


def visible_threads(user: Actor) -> QuerySet[Thread]:
    """Return the threads ``user`` may open: hidden ones are for staff only."""
    if not access.can_read(user):
        return Thread.objects.none()
    threads = Thread.objects.all()
    if access.is_moderator(user):
        return threads
    return threads.filter(is_hidden=False).exclude(
        category__access=CategoryAccess.STAFF_ONLY
    )


def categories_with_counts(user: Actor) -> QuerySet[Category]:
    """Return categories annotated with how many threads ``user`` can see."""
    if access.is_moderator(user):
        return Category.objects.annotate(thread_count=Count("threads", distinct=True))
    visible = Q(threads__is_hidden=False)
    return Category.objects.exclude(access=CategoryAccess.STAFF_ONLY).annotate(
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


def game_threads(user: Actor, game_id: int) -> QuerySet[Thread]:
    """Return the threads about one game that ``user`` may open, newest first."""
    return (
        visible_threads(user)
        .filter(game_id=game_id)
        .select_related("author")
        .order_by("-last_post_at", "-id")
    )


MIN_SEARCH_LENGTH = 2
MAX_SEARCH_LENGTH = 100


def clean_search_term(raw: str | None) -> str:
    """Return the search text trimmed and capped, or ``""`` when too short."""
    term = " ".join((raw or "").split())[:MAX_SEARCH_LENGTH]
    return term if len(term) >= MIN_SEARCH_LENGTH else ""


def search_threads(user: Actor, raw_term: str | None) -> QuerySet[Thread]:
    """Return the threads ``user`` may open whose title or a post matches.

    Built on ``visible_threads`` so hidden threads stay staff-only. A hidden
    post never matches for members, so removed text cannot be found by search.
    Each word must appear in the title or in one post body (case-insensitive).
    """
    term = clean_search_term(raw_term)
    if not term:
        return Thread.objects.none()
    post_scope = Post.objects.filter(thread=OuterRef("pk"))
    if not access.is_moderator(user):
        post_scope = post_scope.filter(is_hidden=False)
    threads = visible_threads(user)
    for word in term.split():
        threads = threads.filter(
            Q(title__icontains=word) | Exists(post_scope.filter(body__icontains=word))
        )
    return threads.select_related("author", "category").order_by("-last_post_at", "-id")


def thread_posts(thread: Thread) -> QuerySet[Post]:
    """Return a thread's posts, oldest first, with authors loaded."""
    return thread.posts.select_related("author")
