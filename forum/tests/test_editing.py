"""Tests for editing your own forum post."""

from datetime import timedelta

import pytest
import time_machine
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from forum.models import Post
from forum.services import editing
from forum.tests.factories import PostFactory, ThreadFactory

pytestmark = pytest.mark.django_db


def _post(**kwargs: object) -> Post:
    """Return a post by a fresh author in a fresh thread."""
    return PostFactory.create(**kwargs)


def _author(post: Post) -> User:
    """Return the post's author; the factory always sets one."""
    author = post.author
    assert isinstance(author, User)
    return author


def test_author_edits_and_old_text_is_kept() -> None:
    """An edit replaces the body, marks it edited and stores the old text."""
    post = _post(body="first draft")
    editing.edit_post(_author(post), post, body="  second draft ")
    post.refresh_from_db()
    assert post.body == "second draft"
    assert post.edited_at is not None
    assert [r.body for r in post.revisions.all()] == ["first draft"]


def test_unchanged_save_is_ignored() -> None:
    """Saving the same text neither marks the post edited nor adds a revision."""
    post = _post(body="same")
    editing.edit_post(_author(post), post, body="same")
    post.refresh_from_db()
    assert post.edited_at is None
    assert post.revisions.count() == 0


def test_only_the_author_may_edit() -> None:
    """Another member and staff are both refused."""
    post = _post()
    for other in (UserFactory.create(), UserFactory.create(staff=True)):
        with pytest.raises(editing.EditNotAllowedError):
            editing.edit_post(other, post, body="hijacked")


def test_edit_window(clock: time_machine.Traveller) -> None:
    """Editing closes after the window; 0 removes the limit."""
    post = _post()
    author = _author(post)
    assert editing.edit_block_reason(author, post) is None
    clock.shift(timedelta(minutes=31))
    reason = editing.edit_block_reason(author, post)
    assert reason is not None
    assert "30 minutes" in reason


def test_zero_window_means_no_limit(
    clock: time_machine.Traveller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the window at 0 an old post can still be edited."""
    monkeypatch.setenv("FORUM_EDIT_WINDOW_MINUTES", "0")
    post = _post()
    clock.shift(timedelta(days=30))
    assert editing.edit_block_reason(_author(post), post) is None


def test_locked_thread_hidden_post_and_hidden_thread_block_edits() -> None:
    """Moderation state closes editing."""
    locked = _post(thread=ThreadFactory.create(is_locked=True))
    assert editing.edit_block_reason(locked.author, locked) is not None
    hidden = _post(is_hidden=True)
    assert editing.edit_block_reason(hidden.author, hidden) is not None
    gone = _post(thread=ThreadFactory.create(is_hidden=True))
    assert editing.edit_block_reason(gone.author, gone) is not None


def test_history_is_staff_only() -> None:
    """Members get PermissionDenied; staff get the revisions."""
    post = _post(body="a")
    editing.edit_post(_author(post), post, body="b")
    with pytest.raises(PermissionDenied):
        editing.post_history(_author(post), post)
    assert [
        r.body for r in editing.post_history(UserFactory.create(staff=True), post)
    ] == ["a"]


def test_edit_view_flow(client: Client) -> None:
    """The author opens the form, saves, and the thread shows 'edited'."""
    post = _post(body="old")
    client.force_login(_author(post))
    url = reverse("forum:edit_post", args=[post.pk])
    assert "old" in client.get(url).content.decode()
    response = client.post(url, {"body": "new text"})
    assert response.status_code == 302
    page = client.get(reverse("forum:thread", args=[post.thread.slug])).content.decode()
    assert "new text" in page
    assert "edited" in page
    assert url in page
    assert reverse("forum:post_history", args=[post.pk]) not in page


def test_edit_view_permissions(client: Client) -> None:
    """Anonymous, other member and staff cannot open or submit the form."""
    post = _post(body="mine")
    url = reverse("forum:edit_post", args=[post.pk])
    assert client.get(url).status_code == 302
    assert client.post(url, {"body": "x"}).status_code == 302
    for other in (UserFactory.create(), UserFactory.create(staff=True)):
        client.force_login(other)
        assert client.get(url).status_code == 403
        assert client.post(url, {"body": "x"}).status_code == 403
    post.refresh_from_db()
    assert post.body == "mine"


def test_edit_view_rejects_empty_body(client: Client) -> None:
    """A blank body is a form error and changes nothing."""
    post = _post(body="keep")
    client.force_login(_author(post))
    response = client.post(reverse("forum:edit_post", args=[post.pk]), {"body": " "})
    assert response.status_code == 400
    post.refresh_from_db()
    assert post.body == "keep"


def test_edit_button_hidden_for_others_and_history_link_for_staff(
    client: Client,
) -> None:
    """Only the author sees Edit; only staff see the history link."""
    post = _post(body="v1")
    editing.edit_post(_author(post), post, body="v2")
    thread_url = reverse("forum:thread", args=[post.thread.slug])
    edit_url = reverse("forum:edit_post", args=[post.pk])
    history_url = reverse("forum:post_history", args=[post.pk])
    client.force_login(UserFactory.create())
    page = client.get(thread_url).content.decode()
    assert edit_url not in page
    assert history_url not in page
    client.force_login(UserFactory.create(staff=True))
    page = client.get(thread_url).content.decode()
    assert edit_url not in page
    assert history_url in page
    history = client.get(history_url)
    assert history.status_code == 200
    assert "v1" in history.content.decode()


def test_history_view_refuses_members_and_anonymous(client: Client) -> None:
    """The history page is for staff only."""
    post = _post()
    url = reverse("forum:post_history", args=[post.pk])
    assert client.get(url).status_code == 302
    client.force_login(_author(post))
    assert client.get(url).status_code == 403
