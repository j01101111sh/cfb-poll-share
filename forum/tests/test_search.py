"""Tests for forum search: matching and who may find what."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from forum.models import Thread
from forum.services.queries import clean_search_term, search_threads
from forum.tests.factories import PostFactory, ThreadFactory

pytestmark = pytest.mark.django_db


def _thread(title: str, body: str, **kwargs: object) -> Thread:
    """Return a thread titled ``title`` whose opening post says ``body``."""
    thread = ThreadFactory.create(title=title, **kwargs)
    PostFactory.create(thread=thread, author=thread.author, body=body)
    return thread


def test_clean_search_term_trims_and_requires_two_characters() -> None:
    """Short or empty terms clean to an empty string; spaces collapse."""
    assert clean_search_term(None) == ""
    assert clean_search_term(" a ") == ""
    assert clean_search_term("  big   ten ") == "big ten"
    assert len(clean_search_term("x" * 500)) == 100


def test_search_matches_title_and_post_body() -> None:
    """A word in the title or in any post finds the thread, ignoring case."""
    by_title = _thread("Playoff Seeding", "nothing here")
    by_body = _thread("Other", "I love the option offense")
    _thread("Unrelated", "nope")
    user = UserFactory.create()
    assert set(search_threads(user, "playoff")) == {by_title}
    assert set(search_threads(user, "OPTION")) == {by_body}


def test_search_requires_every_word() -> None:
    """Each word must match, though not necessarily in the same place."""
    both = _thread("Offense talk", "defense too")
    _thread("Offense only", "nothing")
    assert set(search_threads(UserFactory.create(), "offense defense")) == {both}


def test_search_hides_hidden_threads_and_posts_from_members() -> None:
    """Hidden threads and hidden post text are found by staff only."""
    hidden_thread = _thread("Secret plan", "x", is_hidden=True)
    thread = _thread("Visible", "ok")
    PostFactory.create(thread=thread, body="removed zebra text", is_hidden=True)
    member, staff = UserFactory.create(), UserFactory.create(staff=True)
    assert not search_threads(member, "secret").exists()
    assert not search_threads(member, "zebra").exists()
    assert set(search_threads(staff, "secret")) == {hidden_thread}
    assert set(search_threads(staff, "zebra")) == {thread}


def test_search_returns_nothing_for_anonymous_and_short_terms() -> None:
    """Signed-out users and one-letter terms get no results."""
    _thread("Alpha", "beta")
    assert not search_threads(None, "alpha").exists()
    assert not search_threads(UserFactory.create(), "a").exists()


def test_search_view_permissions(client: Client) -> None:
    """Anonymous visitors are redirected; members and staff see results."""
    thread = _thread("Heisman race", "talk")
    url = reverse("forum:search")
    response = client.get(url, {"q": "heisman"})
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))
    for user in (UserFactory.create(), UserFactory.create(staff=True)):
        client.force_login(user)
        response = client.get(url, {"q": "heisman"})
        assert response.status_code == 200
        assert thread.title in response.content.decode()


def test_search_view_messages_and_escaping(client: Client) -> None:
    """The page prompts for a term, reports no match, and escapes the query."""
    client.force_login(UserFactory.create())
    url = reverse("forum:search")
    assert "at least two characters" in client.get(url).content.decode()
    html = client.get(url, {"q": "<script>x</script>"}).content.decode()
    assert "<script>x" not in html
    assert "No threads match" in html


def test_forum_index_has_search_form(client: Client) -> None:
    """The forum home links to search."""
    client.force_login(UserFactory.create())
    html = client.get(reverse("forum:index")).content.decode()
    assert reverse("forum:search") in html
