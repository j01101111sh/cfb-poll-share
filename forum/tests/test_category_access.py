"""Tests for per-category permissions: open, read-only and staff-only."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import Notification, NotificationKind
from accounts.tests.factories import UserFactory
from forum.models import CategoryAccess, Post, Thread
from forum.services import access, editing
from forum.services.posting import PostingNotAllowedError, create_reply, create_thread
from forum.services.queries import (
    categories_with_counts,
    game_threads,
    search_threads,
    visible_threads,
)
from forum.tests.factories import CategoryFactory, PostFactory, ThreadFactory
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db


def _thread_in(category_access: CategoryAccess, **kwargs: object) -> Thread:
    """Return a thread (with an opening post) in a category of that access."""
    category = CategoryFactory.create(access=category_access)
    thread = ThreadFactory.create(category=category, **kwargs)
    PostFactory.create(thread=thread, author=thread.author)
    return thread


def test_open_is_the_default() -> None:
    """A new category behaves as before: everyone reads and posts."""
    category = CategoryFactory.create()
    assert category.access == CategoryAccess.OPEN
    member = UserFactory.create()
    assert access.category_block_reason(member, category) is None
    assert access.posting_block_reason(member, category=category) is None


def test_read_only_blocks_members_but_not_staff() -> None:
    """Members can read a read-only category; only staff may post in it."""
    category = CategoryFactory.create(access=CategoryAccess.READ_ONLY)
    member = UserFactory.create()
    staff = UserFactory.create(staff=True)
    assert access.can_view_category(member, category)
    assert access.posting_block_reason(member, category=category) == (
        access.READ_ONLY_MESSAGE
    )
    assert access.posting_block_reason(staff, category=category) is None
    with pytest.raises(PostingNotAllowedError):
        create_thread(member, category, title="Hi", body="Hello")
    thread = create_thread(staff, category, title="News", body="Season starts")
    with pytest.raises(PostingNotAllowedError):
        create_reply(member, thread, body="Nice")
    assert create_reply(staff, thread, body="Update").thread == thread


def test_staff_only_is_invisible_to_members() -> None:
    """Members cannot view, post in, search or count a staff-only category."""
    thread = _thread_in(CategoryAccess.STAFF_ONLY, title="Moderator chatter")
    member = UserFactory.create()
    staff = UserFactory.create(staff=True)
    assert not access.can_view_category(member, thread.category)
    assert not access.can_view_thread(member, thread)
    assert access.can_view_thread(staff, thread)
    assert access.posting_block_reason(member, thread) == access.UNAVAILABLE_MESSAGE
    assert thread not in visible_threads(member)
    assert thread in visible_threads(staff)
    assert thread not in search_threads(member, "chatter")
    assert thread in search_threads(staff, "chatter")
    assert thread.category not in categories_with_counts(member)
    assert thread.category in categories_with_counts(staff)


def test_staff_only_threads_stay_off_the_game_page_list() -> None:
    """A staff-only thread about a game is not listed for members."""
    game = GameFactory.create()
    thread = _thread_in(CategoryAccess.STAFF_ONLY, game=game)
    assert thread not in game_threads(UserFactory.create(), game.pk)
    assert thread in game_threads(UserFactory.create(staff=True), game.pk)


def test_member_cannot_edit_in_a_read_only_category() -> None:
    """An old post in a category that later became read-only is frozen."""
    thread = _thread_in(CategoryAccess.READ_ONLY)
    post = thread.posts.get()
    assert editing.edit_block_reason(post.author, post) == access.READ_ONLY_MESSAGE


def test_reply_does_not_notify_an_author_who_lost_access() -> None:
    """The thread author of a staff-only thread gets no unreadable link."""
    thread = _thread_in(CategoryAccess.STAFF_ONLY)
    create_reply(UserFactory.create(staff=True), thread, body="Noted")
    assert not Notification.objects.filter(kind=NotificationKind.FORUM_REPLY).exists()


def test_views_enforce_category_access(client: Client) -> None:
    """Pages 404 or refuse as the access level says, for each kind of visitor."""
    read_only = _thread_in(CategoryAccess.READ_ONLY)
    hidden = _thread_in(CategoryAccess.STAFF_ONLY)
    client.force_login(UserFactory.create())

    index = client.get(reverse("forum:index")).content.decode()
    assert read_only.category.name in index
    assert hidden.category.name not in index

    listing = client.get(reverse("forum:category", args=[read_only.category.slug]))
    assert listing.status_code == 200
    assert reverse("forum:new_thread", args=[read_only.category.slug]) not in (
        listing.content.decode()
    )
    assert access.READ_ONLY_MESSAGE in listing.content.decode()
    assert client.get(reverse("forum:thread", args=[read_only.slug])).status_code == 200

    form_url = reverse("forum:new_thread", args=[read_only.category.slug])
    assert client.get(form_url).status_code == 200  # shows the reason
    refused = client.post(form_url, {"title": "T", "body": "B"})
    assert refused.status_code == 403
    assert Thread.objects.filter(category=read_only.category).count() == 1
    reply = client.post(reverse("forum:thread", args=[read_only.slug]), {"body": "x"})
    assert reply.status_code == 403
    assert Post.objects.filter(thread=read_only).count() == 1

    for url in (
        reverse("forum:category", args=[hidden.category.slug]),
        reverse("forum:new_thread", args=[hidden.category.slug]),
        reverse("forum:thread", args=[hidden.slug]),
    ):
        assert client.get(url).status_code == 404, url
    assert (
        client.post(
            reverse("forum:new_thread", args=[hidden.category.slug]),
            {"title": "T", "body": "B"},
        ).status_code
        == 404
    )


def test_staff_use_every_category(client: Client) -> None:
    """Staff read and post in read-only and staff-only categories."""
    read_only = CategoryFactory.create(access=CategoryAccess.READ_ONLY)
    staff_only = CategoryFactory.create(access=CategoryAccess.STAFF_ONLY)
    client.force_login(UserFactory.create(staff=True))
    for category in (read_only, staff_only):
        url = reverse("forum:new_thread", args=[category.slug])
        assert (
            client.get(reverse("forum:category", args=[category.slug])).status_code
            == 200
        )
        response = client.post(url, {"title": "Notice", "body": "Hello"})
        assert response.status_code == 302, category.slug
    assert Thread.objects.count() == 2
