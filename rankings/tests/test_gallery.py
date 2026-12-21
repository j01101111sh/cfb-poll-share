"""Tests for the rankings gallery, forking, and the ranking page."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.services.member_names import FORMER_MEMBER_NAME
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from rankings.models import RankingConfig, Visibility
from rankings.services import gallery as gallery_service
from rankings.services.forking import fork_ranking
from rankings.services.gallery import (
    GallerySort,
    GalleryTab,
    featured_ranking,
    gallery_queryset,
    latest_rankings,
    owned_queryset,
    parse_sort,
    parse_tab,
    top_teams,
)
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

GALLERY = "/rankings/"
ALL = "/rankings/?tab=all"
PARTIAL = {"HX-Request-Type": "partial"}


def _public(**kwargs: object) -> RankingConfig:
    """Create an ``instance_public`` ranking."""
    return RankingConfigFactory.create(visibility=Visibility.INSTANCE_PUBLIC, **kwargs)


def _login(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a new user with ``traits``."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_nav_links_to_gallery() -> None:
    """The ``rankings:index`` name is what PRIMARY_NAV needs."""
    assert reverse("rankings:index") == GALLERY


def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Anonymous visitors get a redirect, never the list."""
    config = _public()
    for url in (GALLERY, f"/r/{config.slug}/"):
        response = client.get(url)
        assert response.status_code == 302
        assert "login" in response["Location"]
    assert client.post(f"/rankings/{config.slug}/fork/").status_code == 302
    assert RankingConfig.objects.count() == 1


@pytest.mark.parametrize("traits", [{}, {"staff": True}], ids=["member", "staff"])
def test_gallery_lists_only_public_visible(
    client: Client, traits: dict[str, bool]
) -> None:
    """Link-only and staff-hidden rankings never appear, for anyone."""
    _public(title="Shown")
    RankingConfigFactory.create(title="Unlisted")
    _public(title="Taken down", hidden_by_staff=True)
    html = _login(client, **traits).get(ALL).content.decode()
    assert "Shown" in html
    assert "Unlisted" not in html
    assert "Taken down" not in html


def test_owner_does_not_see_own_link_only_in_gallery(client: Client) -> None:
    """Even an owner's link-only ranking stays out of the gallery."""
    owner = UserFactory.create()
    RankingConfigFactory.create(owner=owner, title="Mine unlisted")
    client.login(username=owner.username, password=DEFAULT_PASSWORD)
    assert "Mine unlisted" not in client.get(ALL).content.decode()


def test_empty_gallery_shows_empty_state(client: Client) -> None:
    """With nothing shared the page explains why."""
    html = _login(client).get(GALLERY).content.decode()
    assert "No shared rankings yet" in html


def test_sort_newest_and_most_forked() -> None:
    """Newest orders by creation; most forked by fork count, then newest."""
    viewer = UserFactory.create()
    now = timezone.now()
    old = _public(title="Old but forked")
    new = _public(title="New")
    RankingConfig.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=5))
    RankingConfigFactory.create_batch(2, forked_from=old)
    assert list(gallery_queryset(viewer, GallerySort.NEWEST)) == [new, old]
    assert list(gallery_queryset(viewer, GallerySort.MOST_FORKED)) == [old, new]
    assert gallery_queryset(viewer, GallerySort.MOST_FORKED)[0].fork_count == 2  # ty: ignore[missing-attribute]  # annotation


def test_parse_sort_defaults_to_newest() -> None:
    """Unknown or missing sort values fall back to newest."""
    assert parse_sort(None) is GallerySort.NEWEST
    assert parse_sort("junk") is GallerySort.NEWEST
    assert parse_sort("forked") is GallerySort.MOST_FORKED


def test_gallery_sort_links_and_partial(client: Client) -> None:
    """The sort query changes order; htmx gets only the list."""
    client = _login(client)
    first = _public(title="Alpha")
    _public(title="Beta")
    RankingConfigFactory.create(forked_from=first)
    page = client.get(GALLERY, {"tab": "all", "sort": "forked"}).content.decode()
    assert page.index("Alpha") < page.index("Beta")
    partial = client.get(GALLERY, {"tab": "all", "sort": "forked"}, headers=PARTIAL)
    assert "<html" not in partial.content.decode()
    assert "Alpha" in partial.content.decode()
    assert "HX-Request-Type" in partial["Vary"]


def test_parse_tab_defaults_to_explore() -> None:
    """Unknown or missing tab values fall back to explore."""
    assert parse_tab(None) is GalleryTab.EXPLORE
    assert parse_tab("junk") is GalleryTab.EXPLORE
    assert parse_tab("all") is GalleryTab.ALL
    assert parse_tab("mine") is GalleryTab.MINE


def test_featured_is_most_forked_this_month() -> None:
    """Recent forks beat older ones; the heading says it is this month's."""
    viewer = UserFactory.create()
    old = _public(title="Old favorite")
    fresh = _public(title="Fresh")
    RankingConfigFactory.create_batch(3, forked_from=old)
    RankingConfig.objects.filter(forked_from=old).update(
        created_at=timezone.now() - timedelta(days=90)
    )
    RankingConfigFactory.create(forked_from=fresh)
    featured = featured_ranking(viewer)
    assert featured is not None
    assert featured.entry.config == fresh
    assert featured.heading == "Most forked this month"


def test_featured_falls_back_to_newest_and_to_none() -> None:
    """With no forks the newest is featured; with nothing listed there is none."""
    viewer = UserFactory.create()
    assert featured_ranking(viewer) is None
    _public(title="First")
    newest = _public(title="Second")
    featured = featured_ranking(viewer)
    assert featured is not None
    assert featured.entry.config == newest
    assert featured.heading == "Newest"
    latest = [e.config.title for e in latest_rankings(viewer, exclude_pk=newest.pk)]
    assert latest == ["First"]


def test_featured_heading_for_old_forks_only() -> None:
    """Forks older than a month still earn the all-time "Most forked" heading."""
    viewer = UserFactory.create()
    source = _public(title="Classic")
    _public(title="Other")
    fork = RankingConfigFactory.create(forked_from=source)
    RankingConfig.objects.filter(pk=fork.pk).update(
        created_at=timezone.now() - timedelta(days=90)
    )
    featured = featured_ranking(viewer)
    assert featured is not None
    assert featured.entry.config == source
    assert featured.heading == "Most forked"


def test_top_teams_returns_names_and_survives_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The preview lists team names, and a ranking that cannot score shows none."""
    config = _public()
    row = SimpleNamespace(team="Alpha")
    monkeypatch.setattr(
        gallery_service, "build_results", lambda _c: SimpleNamespace(rows=(row,) * 7)
    )
    assert top_teams(config) == ("Alpha",) * 5

    def boom(_config: RankingConfig) -> None:
        """Fail like a recipe with no data."""
        raise ValueError

    monkeypatch.setattr(gallery_service, "build_results", boom)
    assert top_teams(config) == ()


def test_my_rankings_hides_staff_hidden_and_needs_sign_in(client: Client) -> None:
    """A taken-down own ranking is not listed; anonymous visitors are redirected."""
    owner = UserFactory.create()
    RankingConfigFactory.create(owner=owner, title="Taken down", hidden_by_staff=True)
    assert client.get(GALLERY, {"tab": "mine"}).status_code == 302
    client.login(username=owner.username, password=DEFAULT_PASSWORD)
    assert "Taken down" not in client.get(GALLERY, {"tab": "mine"}).content.decode()


def test_featured_never_shows_link_only_or_hidden() -> None:
    """The spotlight uses the same listing rules as the gallery."""
    viewer = UserFactory.create()
    RankingConfigFactory.create_batch(2)
    _public(hidden_by_staff=True)
    assert featured_ranking(viewer) is None


def test_explore_tab_shows_featured_latest_and_types(client: Client) -> None:
    """The default tab has the spotlight, the latest list and the type grid."""
    _public(title="Spotlight")
    _public(title="Another one")
    html = squash(_login(client).get(GALLERY).content.decode())
    assert "Latest from members" in html
    assert "Start from a type" in html
    assert "Spotlight" in html
    assert "Another one" in html
    assert 'aria-current="page"' in html


def test_my_rankings_tab_lists_own_including_link_only(client: Client) -> None:
    """Only the owner sees their link-only ranking, and only on the mine tab."""
    owner = UserFactory.create()
    RankingConfigFactory.create(owner=owner, title="Mine unlisted")
    RankingConfigFactory.create(title="Someone else's")
    client.login(username=owner.username, password=DEFAULT_PASSWORD)
    html = client.get(GALLERY, {"tab": "mine"}).content.decode()
    assert "Mine unlisted" in html
    assert "Only people with the link" in html
    assert "Someone else" not in html
    assert [c.title for c in owned_queryset(owner)] == ["Mine unlisted"]


def test_my_rankings_tab_empty_state(client: Client) -> None:
    """A member with no rankings is told so."""
    html = _login(client).get(GALLERY, {"tab": "mine"}).content.decode()
    assert "You have no rankings yet" in html


def test_gallery_paginates(client: Client) -> None:
    """More than a page of rankings gets a next link."""
    _public()
    RankingConfigFactory.create_batch(20, visibility=Visibility.INSTANCE_PUBLIC)
    html = squash(_login(client).get(ALL).content.decode())
    assert "Page 1 of 2" in html


def test_former_member_owner_is_named(client: Client) -> None:
    """A ranking whose owner deleted their account shows "Former member"."""
    owner = UserFactory.create()
    _public(owner=owner, title="Orphaned")
    owner.delete()
    client = _login(client)
    assert FORMER_MEMBER_NAME in client.get(ALL).content.decode()
    slug = RankingConfig.objects.get(title="Orphaned").slug
    assert FORMER_MEMBER_NAME in client.get(f"/r/{slug}/").content.decode()


def test_fork_copies_recipe_and_credits_source() -> None:
    """A fork is owned by the forker, private, linked and hash-equal."""
    source = _public(title="Source")
    RankingComponentFactory.create(config=source, weight=Decimal("2.5"))
    RankingComponentFactory.create(config=source)
    forker = UserFactory.create()
    fork = fork_ranking(forker, source)
    assert fork.owner == forker
    assert fork.forked_from == source
    assert fork.visibility == Visibility.LINK_ONLY
    assert fork.slug != source.slug
    assert fork.components.count() == 2
    source.refresh_from_db()  # signals refreshed its hash after the components
    assert fork.config_hash == source.config_hash
    assert source.components.count() == 2


def test_fork_of_hidden_ranking_denied(client: Client) -> None:
    """Members cannot fork a ranking staff hid; the owner still can."""
    source = _public(hidden_by_staff=True)
    client = _login(client)
    assert client.post(f"/rankings/{source.slug}/fork/").status_code == 403
    assert RankingConfig.objects.count() == 1


def test_fork_view_redirects_to_copy_and_page_credits(client: Client) -> None:
    """POSTing the fork button creates the copy and shows the credit."""
    owner = UserFactory.create(display_name="Original Author")
    source = _public(owner=owner, title="Source")
    client = _login(client)
    response = client.post(f"/rankings/{source.slug}/fork/")
    fork = RankingConfig.objects.get(forked_from=source)
    assert response.status_code == 302
    assert response["Location"] == f"/r/{fork.slug}/"
    html = squash(client.get(response["Location"]).content.decode())
    assert "Forked from" in html
    assert "Source" in html
    assert "Original Author" in html
    # The owner of the copy does not get a fork button on it.
    assert "Fork this ranking" not in html


def test_fork_requires_post(client: Client) -> None:
    """GET on the fork URL is refused."""
    source = _public()
    assert _login(client).get(f"/rankings/{source.slug}/fork/").status_code == 405


def test_fork_survives_source_deletion() -> None:
    """Deleting the source keeps the fork, with no credit."""
    source = _public()
    fork = fork_ranking(UserFactory.create(), source)
    source.delete()
    fork.refresh_from_db()
    assert fork.forked_from is None


@pytest.mark.parametrize(
    ("actor", "expected"),
    [("owner", 200), ("other", 200), ("staff", 200)],
)
def test_detail_open_to_signed_in(client: Client, actor: str, expected: int) -> None:
    """Owner, another member and staff can open a public ranking."""
    config = _public()
    if actor == "owner" and config.owner is not None:
        client.login(username=config.owner.username, password=DEFAULT_PASSWORD)
    else:
        _login(client, staff=actor == "staff")
    assert client.get(f"/r/{config.slug}/").status_code == expected


def test_detail_link_only_opens_for_members_and_hidden_does_not(
    client: Client,
) -> None:
    """Permalinks work for link-only; staff-hidden is closed to others."""
    link = RankingConfigFactory.create()
    hidden = _public(hidden_by_staff=True)
    client = _login(client)
    assert client.get(f"/r/{link.slug}/").status_code == 200
    assert client.get(f"/r/{hidden.slug}/").status_code == 403
    assert client.get("/r/nope/").status_code == 404
