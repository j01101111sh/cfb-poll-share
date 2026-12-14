"""Tests for a ranking's shareable image (#496)."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils.text import slugify

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.svg import svg_texts
from rankings.models import RankingConfig, Visibility
from rankings.services.ranking_results import build_results
from rankings.services.share_card import parse_top, ranking_card
from rankings.tests.support_results import build_ranking

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Results are cached by recipe, so start every test with an empty cache."""
    cache.clear()


def _url(config: RankingConfig, query: str = "") -> str:
    """Return the image URL of ``config``."""
    return reverse("rankings:image", args=[config.slug]) + query


def _login(user: User | None) -> Client:
    """Return a client signed in as ``user``, or anonymous."""
    client = Client()
    if user is not None:
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_the_card_lists_the_ranked_teams_in_order() -> None:
    """The owner fetches an SVG with every team, best first."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    owner = fixture.config.owner
    response = _login(owner).get(_url(fixture.config))
    assert response.status_code == 200
    assert response["Content-Type"] == "image/svg+xml"
    texts = svg_texts(response.content)
    assert [t for t in texts if t in {"Alpha", "Bravo", "Charlie"}] == [
        "Alpha",
        "Bravo",
        "Charlie",
    ]


def test_top_is_limited_to_the_offered_sizes() -> None:
    """Only 10 and 25 are offered; anything else falls back to 10."""
    assert parse_top("25") == 25
    assert parse_top("7") == 10
    assert parse_top("abc") == 10
    assert parse_top("") == 10


def test_the_card_stops_at_top_n() -> None:
    """The rows are cut at the chosen size and the subtitle says how many."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    results = build_results(fixture.config)
    card = ranking_card(fixture.config, results, 2)
    assert [row.label for row in card.rows] == ["Alpha", "Bravo"]
    assert card.subtitle.startswith("Top 2")


@pytest.mark.parametrize(
    ("visibility", "linked"),
    [(Visibility.INSTANCE_PUBLIC, True), (Visibility.LINK_ONLY, False)],
)
def test_only_a_public_ranking_has_its_link_in_the_footer(
    visibility: Visibility, linked: bool
) -> None:
    """A link-only ranking's address is never drawn into a picture."""
    fixture = build_ranking(visibility=visibility)
    card = ranking_card(fixture.config, build_results(fixture.config), 10)
    assert (f"/r/{fixture.config.slug}/" in card.footer) is linked


@pytest.mark.parametrize("slug", ["abcdef-ghijk", "pin-_rp-g--fr", "A_b--C_d-"])
def test_download_is_an_attachment(slug: str) -> None:
    """``download=1`` saves a file named for the ranking, whatever its slug holds.

    Random slugs can contain ``-`` and ``_``, and the file name is slugified, so
    the check compares against the slugified form. A fixed slug with a double dash
    used to make this test fail now and then.
    """
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    fixture.config.slug = slug
    fixture.config.save(update_fields=["slug"])
    response = _login(fixture.config.owner).get(_url(fixture.config, "?download=1"))
    assert "attachment" in response["Content-Disposition"]
    assert slugify(slug) in response["Content-Disposition"]


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 200), ("other", 200), ("staff", 200), ("anonymous", 302)],
)
def test_visible_ranking_permissions(who: str, status: int) -> None:
    """Any signed-in member may fetch a ranking's picture; anonymous may not."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    users: dict[str, User | None] = {
        "owner": fixture.config.owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
        "anonymous": None,
    }
    assert _login(users[who]).get(_url(fixture.config)).status_code == status


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 200), ("other", 403), ("staff", 200), ("anonymous", 302)],
)
def test_a_hidden_ranking_is_as_closed_as_its_page(who: str, status: int) -> None:
    """Staff hiding a ranking closes its picture to everyone but owner and staff."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC, hidden_by_staff=True)
    users: dict[str, User | None] = {
        "owner": fixture.config.owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
        "anonymous": None,
    }
    assert _login(users[who]).get(_url(fixture.config)).status_code == status


def test_unknown_ranking_is_not_found() -> None:
    """A slug that does not exist answers 404."""
    assert (
        _login(UserFactory.create())
        .get(reverse("rankings:image", args=["nope"]))
        .status_code
        == 404
    )


def test_the_page_shows_the_picture_with_alt_text_and_both_sizes() -> None:
    """The ranking page embeds the image, describes it and offers top 10 and 25."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    body = (
        _login(fixture.config.owner)
        .get(reverse("rankings:detail", args=[fixture.config.slug]))
        .content.decode()
    )
    assert f"/r/{fixture.config.slug}/image/?top=10" in body
    assert 'alt="' in body
    assert "#1 Alpha" in body
    assert "Top 25" in body
    assert "Download SVG" in body
