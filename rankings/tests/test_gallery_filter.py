"""Tests for searching and filtering the rankings gallery (#812)."""

import pytest
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.tests.factories import PredictiveModelFactory
from rankings.models import Mode, RankingConfig, Visibility
from rankings.services.gallery_filter import (
    GalleryFilters,
    RankingKind,
    apply_filters,
    parse_kind,
)
from rankings.tests.factories import RankingConfigFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

GALLERY = "/rankings/"


def _public(**kwargs: object) -> RankingConfig:
    """Create an ``instance_public`` ranking."""
    return RankingConfigFactory.create(visibility=Visibility.INSTANCE_PUBLIC, **kwargs)


def _titles(filters: GalleryFilters, viewer_id: int | None = None) -> set[str]:
    """Return the titles that survive ``filters``."""
    return {
        c.title
        for c in apply_filters(
            RankingConfig.objects.all(), filters, viewer_id=viewer_id
        )
    }


def test_search_matches_title_and_owner_case_insensitively() -> None:
    """The text matches the title, the display name or the username."""
    _public(title="Resume Poll", owner=UserFactory.create(username="dana"))
    _public(
        title="Other",
        owner=UserFactory.create(username="m1", display_name="Marcus Hill"),
    )
    _public(title="Third", owner=UserFactory.create(username="zed"))
    assert _titles(GalleryFilters(query="resume")) == {"Resume Poll"}
    assert _titles(GalleryFilters(query="MARCUS")) == {"Other"}
    assert _titles(GalleryFilters(query="zed")) == {"Third"}
    assert len(_titles(GalleryFilters())) == 3


def test_kind_filters_follow_the_list_labels() -> None:
    """Each kind selects the rankings the list labels with that name."""
    base = _public(title="plain")
    _public(title="manual", mode=Mode.MANUAL, week=1)
    _public(title="points", mode=Mode.POINTS)
    _public(title="staged", mode=Mode.STAGED)
    _public(title="consensus", combine_method="mean")
    _public(title="adjusted", mode=Mode.MANUAL, week=1, adjusted_from=base)
    expected = {
        RankingKind.FORMULA: {"plain"},
        RankingKind.MANUAL: {"manual"},
        RankingKind.POINTS: {"points"},
        RankingKind.STAGED: {"staged"},
        RankingKind.CONSENSUS: {"consensus"},
        RankingKind.ADJUSTED: {"adjusted"},
    }
    for kind, titles in expected.items():
        assert _titles(GalleryFilters(kind=kind)) == titles


def test_predictive_counts_only_models_the_viewer_may_see() -> None:
    """A private model's source ranking is not marked predictive for others."""
    owner = UserFactory.create()
    other = UserFactory.create()
    shown = _public(title="has public model")
    hidden = _public(title="has private model")
    _public(title="no model")
    PredictiveModelFactory.create(
        source_ranking=shown, visibility=Visibility.INSTANCE_PUBLIC
    )
    PredictiveModelFactory.create(
        source_ranking=hidden, owner=owner, visibility=Visibility.LINK_ONLY
    )
    filters = GalleryFilters(predictive=True)
    assert _titles(filters, other.pk) == {"has public model"}
    assert _titles(filters, None) == {"has public model"}
    assert _titles(filters, owner.pk) == {"has public model", "has private model"}


def test_parse_kind_ignores_unknown_values() -> None:
    """A blank or stale kind means no kind filter."""
    assert parse_kind("") is None
    assert parse_kind("nonsense") is None
    assert parse_kind("points") is RankingKind.POINTS


def _login() -> Client:
    """Return a client signed in as a new member."""
    user = UserFactory.create()
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_page_never_shows_private_rankings_in_search() -> None:
    """A search for a link-only ranking's title finds nothing."""
    _public(title="Open board")
    RankingConfigFactory.create(title="Open secret", visibility=Visibility.LINK_ONLY)
    body = _login().get(GALLERY, {"tab": "all", "q": "open"}).content.decode()
    assert "Open board" in body
    assert "Open secret" not in body


def test_page_keeps_search_across_sort_and_shows_empty_state() -> None:
    """Sort links keep the search; no match gives the filtered empty state."""
    _public(title="Alpha")
    client = _login()
    body = client.get(GALLERY, {"tab": "all", "q": "alp"}).content.decode()
    assert "q=alp" in body
    assert "Clear search and filters" in body
    none = client.get(GALLERY, {"tab": "all", "q": "zzz"}).content.decode()
    assert "No rankings match" in none


def test_stale_kind_is_ignored_not_an_error() -> None:
    """An unknown kind in the URL does not break the page."""
    _public(title="Alpha")
    response = _login().get(GALLERY, {"tab": "all", "kind": "bogus"})
    assert response.status_code == 200
    assert "Alpha" in response.content.decode()
