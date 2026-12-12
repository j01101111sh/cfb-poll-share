"""Tests for the forum pages: permissions and the main flows."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from forum.models import Post, PostReport, Thread
from forum.services.categories import seed_categories
from forum.tests.factories import (
    CategoryFactory,
    PostFactory,
    PostReportFactory,
    ThreadFactory,
)
from rankings.tests.factories import RankingConfigFactory
from stats.tests.factories import GameFactory, TeamFactory

pytestmark = pytest.mark.django_db


def _thread_with_post(**kwargs: object) -> Thread:
    """Return a thread that already has its opening post."""
    thread = ThreadFactory.create(**kwargs)
    PostFactory.create(thread=thread, author=thread.author)
    return thread


def test_pages_redirect_anonymous_visitors(client: Client) -> None:
    """Every forum page sends signed-out visitors to the login page."""
    thread = _thread_with_post()
    post = thread.posts.get()
    urls = [
        reverse("forum:index"),
        reverse("forum:category", args=[thread.category.slug]),
        reverse("forum:new_thread", args=[thread.category.slug]),
        reverse("forum:thread", args=[thread.slug]),
        reverse("forum:report_post", args=[post.pk]),
        reverse("forum:reports"),
    ]
    for url in urls:
        response = client.get(url)
        assert response.status_code == 302, url
        assert response["Location"].startswith(reverse("accounts:login")), url
    for url in (
        reverse("forum:thread_moderate", args=[thread.slug, "lock"]),
        reverse("forum:post_moderate", args=[post.pk, "hide"]),
    ):
        assert client.post(url).status_code == 302, url
    assert Thread.objects.get(pk=thread.pk).is_locked is False


def test_index_and_category_list(client: Client) -> None:
    """A member sees categories and a category's threads."""
    seed_categories()
    thread = _thread_with_post()
    client.force_login(UserFactory.create())
    index = client.get(reverse("forum:index"))
    assert index.status_code == 200
    assert "General" in index.content.decode()
    page = client.get(reverse("forum:category", args=[thread.category.slug]))
    assert thread.title in page.content.decode()


def test_hidden_threads_are_not_listed_or_opened_for_members(client: Client) -> None:
    """A hidden thread is absent from lists and answers 404 for members."""
    thread = _thread_with_post(is_hidden=True)
    client.force_login(UserFactory.create())
    listing = client.get(reverse("forum:category", args=[thread.category.slug]))
    assert thread.title not in listing.content.decode()
    assert client.get(reverse("forum:thread", args=[thread.slug])).status_code == 404
    client.force_login(UserFactory.create(staff=True))
    assert client.get(reverse("forum:thread", args=[thread.slug])).status_code == 200


def test_start_thread_and_reply(client: Client) -> None:
    """A member can start a thread, see it rendered safely, and reply."""
    category = CategoryFactory.create()
    client.force_login(UserFactory.create())
    response = client.post(
        reverse("forum:new_thread", args=[category.slug]),
        {"title": "Who is #1?", "body": "I say **Ohio State** <script>x</script>"},
    )
    thread = Thread.objects.get()
    assert response.status_code == 302
    assert response["Location"] == reverse("forum:thread", args=[thread.slug])
    html = client.get(response["Location"]).content.decode()
    assert "<strong>Ohio State</strong>" in html
    assert "<script>x" not in html
    reply = client.post(response["Location"], {"body": "Agreed"})
    assert reply.status_code == 302
    assert Post.objects.filter(thread=thread).count() == 2
    assert "Agreed" in client.get(reply["Location"]).content.decode()


def test_invalid_forms_are_rejected(client: Client) -> None:
    """An empty body shows an error and creates nothing."""
    category = CategoryFactory.create()
    client.force_login(UserFactory.create())
    response = client.post(
        reverse("forum:new_thread", args=[category.slug]), {"title": "x", "body": ""}
    )
    assert response.status_code == 400
    assert not Thread.objects.exists()


def test_locked_thread_refuses_replies(client: Client) -> None:
    """A locked thread shows why and rejects a reply POST."""
    thread = _thread_with_post(is_locked=True)
    client.force_login(UserFactory.create())
    url = reverse("forum:thread", args=[thread.slug])
    assert "locked" in client.get(url).content.decode().lower()
    assert client.post(url, {"body": "hi"}).status_code == 403
    assert thread.posts.count() == 1


def test_young_account_cannot_post(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account-age guard applies to new threads."""
    monkeypatch.setenv("FORUM_MIN_ACCOUNT_AGE_MINUTES", "60")
    category = CategoryFactory.create()
    client.force_login(UserFactory.create())
    response = client.post(
        reverse("forum:new_thread", args=[category.slug]),
        {"title": "t", "body": "b"},
    )
    assert response.status_code == 403
    assert not Thread.objects.exists()


def test_thread_links_ranking_team_and_hides_unopenable_ranking(client: Client) -> None:
    """A thread links a ranking by permalink; a hidden ranking is never linked."""
    category = CategoryFactory.create()
    team = TeamFactory.create()
    ranking = RankingConfigFactory.create()
    client.force_login(UserFactory.create())
    url = reverse("forum:new_thread", args=[category.slug])
    ok = client.post(
        url,
        {
            "title": "About",
            "body": "x",
            "ranking": f"http://testserver/r/{ranking.slug}/",
            "team": team.pk,
        },
    )
    assert ok.status_code == 302
    html = client.get(ok["Location"]).content.decode()
    assert reverse("rankings:detail", args=[ranking.slug]) in html
    assert team.school in html
    hidden = RankingConfigFactory.create(hidden_by_staff=True)
    bad = client.post(url, {"title": "b", "body": "x", "ranking": hidden.slug})
    assert bad.status_code == 400
    assert Thread.objects.count() == 1


def test_report_a_post(client: Client) -> None:
    """A member reports a post and staff see it in the queue."""
    thread = _thread_with_post()
    post = thread.posts.get()
    client.force_login(UserFactory.create())
    response = client.post(
        reverse("forum:report_post", args=[post.pk]),
        {"reason": "spam", "details": "ad"},
    )
    assert response.status_code == 302
    assert PostReport.objects.count() == 1
    member_queue = client.get(reverse("forum:reports"))
    assert member_queue.status_code == 403
    client.force_login(UserFactory.create(staff=True))
    assert "ad" in client.get(reverse("forum:reports")).content.decode()


def test_moderation_requires_staff(client: Client) -> None:
    """A member's moderation POST is refused and changes nothing."""
    thread = _thread_with_post()
    post = PostFactory.create(thread=thread)
    client.force_login(UserFactory.create())
    for url in (
        reverse("forum:thread_moderate", args=[thread.slug, "lock"]),
        reverse("forum:thread_moderate", args=[thread.slug, "delete"]),
        reverse("forum:post_moderate", args=[post.pk, "hide"]),
        reverse("forum:post_moderate", args=[post.pk, "delete"]),
    ):
        assert client.post(url).status_code == 403, url
    report = PostReportFactory.create()
    assert (
        client.post(reverse("forum:report_dismiss", args=[report.pk])).status_code
        == 403
    )
    thread.refresh_from_db()
    assert not thread.is_locked
    assert Post.objects.filter(pk=post.pk, is_hidden=False).exists()


def test_owner_of_a_thread_is_not_a_moderator(client: Client) -> None:
    """Starting a thread gives no power over it."""
    thread = _thread_with_post()
    client.force_login(thread.author)  # ty: ignore[invalid-argument-type]  # factory sets author
    url = reverse("forum:thread_moderate", args=[thread.slug, "lock"])
    assert client.post(url).status_code == 403


def test_staff_moderate(client: Client) -> None:
    """Staff can lock, hide a post, and delete a thread through the views."""
    thread = _thread_with_post()
    reply = PostFactory.create(thread=thread)
    client.force_login(UserFactory.create(staff=True))
    assert (
        client.post(
            reverse("forum:thread_moderate", args=[thread.slug, "lock"])
        ).status_code
        == 302
    )
    assert (
        client.post(reverse("forum:post_moderate", args=[reply.pk, "hide"])).status_code
        == 302
    )
    thread.refresh_from_db()
    reply.refresh_from_db()
    assert thread.is_locked
    assert reply.is_hidden
    member = UserFactory.create()
    client.force_login(member)
    page = client.get(reverse("forum:thread", args=[thread.slug])).content.decode()
    assert "removed by staff" in page
    assert reply.body not in page
    client.force_login(UserFactory.create(staff=True))
    client.post(reverse("forum:thread_moderate", args=[thread.slug, "delete"]))
    assert not Thread.objects.exists()


def test_unknown_actions_404(client: Client) -> None:
    """A made-up action is a 404, not a server error."""
    thread = _thread_with_post()
    client.force_login(UserFactory.create(staff=True))
    assert (
        client.post(
            reverse("forum:thread_moderate", args=[thread.slug, "x"])
        ).status_code
        == 404
    )
    post = thread.posts.get()
    assert (
        client.post(reverse("forum:post_moderate", args=[post.pk, "x"])).status_code
        == 404
    )


def test_game_thread_links_to_the_game_page(client: Client) -> None:
    """A thread about a game shows the matchup as a link to the game page."""
    game = GameFactory.create()
    thread = _thread_with_post(game=game)
    client.force_login(UserFactory.create())
    html = client.get(reverse("forum:thread", args=[thread.slug])).content.decode()
    assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in html
    assert str(game) in html
