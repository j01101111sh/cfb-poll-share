"""Tests for the formula builder pages: create, edit, preview and permissions."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingConfig
from rankings.services.formula import FormulaError
from rankings.services.formula_builder import build_formula_preview, validate_formula
from rankings.tests.factories import RankingConfigFactory
from rankings.tests.support_results import SEASON, build_ranking

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

NEW = "/rankings/new/formula/"
PREVIEW = "/rankings/preview/formula/"
FORMULA = "pts_test - allowed_test"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache."""
    cache.clear()


def _login(user: User) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _options(**extra: str) -> dict[str, str]:
    """Return valid posted options."""
    return {
        "title": "Margin plus",
        "season": str(SEASON),
        "cohort": "fbs",
        "conference": "",
        "missing_policy": "exclude",
        "formula": FORMULA,
        "visibility": "link_only",
        **extra,
    }


def _formula_config() -> RankingConfig:
    """Return a saved formula ranking (with the stats it reads in the warehouse)."""
    fixture = build_ranking()
    fixture.config.components.all().delete()
    fixture.config.formula = FORMULA
    fixture.config.save()
    return fixture.config


def test_validate_names_unknown_stats_with_suggestions() -> None:
    """An unknown stat is an error that suggests the closest real ones."""
    build_ranking()
    with pytest.raises(
        FormulaError, match=r"Unknown stat 'team\.pts_tset'.*team\.pts_test"
    ):
        validate_formula("pts_tset - 1")
    assert validate_formula(FORMULA).variables == ("team.pts_test", "team.allowed_test")


def test_preview_function_reports_problems_and_rows() -> None:
    """The preview gives a problem for bad text and the top teams for good text."""
    build_ranking()
    config = RankingConfig(season_id=SEASON)
    assert build_formula_preview(config, "").problem
    assert "ends too soon" in build_formula_preview(config, "a +").problem
    preview = build_formula_preview(config, FORMULA)
    assert preview.problem == ""
    assert [row.school for row in preview.rows] == ["Alpha", "Bravo", "Charlie"]
    assert preview.rows[0].composite == 30.0


def test_anonymous_is_sent_to_sign_in() -> None:
    """The builder and its preview need a signed-in member."""
    client = Client()
    assert client.get(NEW).status_code == 302
    assert client.post(NEW, _options()).status_code == 302
    assert client.post(PREVIEW, _options()).status_code == 302


def test_page_works_without_javascript_and_has_no_inline_script() -> None:
    """The form is plain HTML; Insert buttons start hidden and nothing is inline."""
    build_ranking()
    response = _login(UserFactory.create()).get(NEW)
    html = response.content.decode()
    assert response.status_code == 200
    assert 'name="formula"' in html
    assert "data-insert-stat" in html
    assert " hidden" in html
    assert "<script>" not in html
    assert 'style="' not in html


def test_create_saves_a_formula_ranking_for_the_member() -> None:
    """A valid post saves the ranking, owned by the member, with no components."""
    build_ranking()
    user = UserFactory.create()
    response = _login(user).post(NEW, _options())
    saved = RankingConfig.objects.get(title="Margin plus")
    assert response.status_code == 302
    assert response["Location"] == reverse("rankings:detail", args=[saved.slug])
    assert saved.owner == user
    assert saved.is_algebraic
    assert saved.formula == FORMULA
    assert saved.components.count() == 0
    assert saved.config_hash


def test_bad_formula_is_not_saved_and_the_error_is_shown() -> None:
    """Invalid text redraws the page with the message and saves nothing."""
    build_ranking()
    before = RankingConfig.objects.count()
    response = _login(UserFactory.create()).post(NEW, _options(formula="pts_test +"))
    assert response.status_code == 200
    assert "ends too soon" in response.content.decode()
    assert RankingConfig.objects.count() == before


def test_unknown_stat_is_not_saved() -> None:
    """A stat that does not exist is a form error."""
    build_ranking()
    before = RankingConfig.objects.count()
    response = _login(UserFactory.create()).post(NEW, _options(formula="nope + 1"))
    assert response.status_code == 200
    assert "Unknown stat" in response.content.decode()
    assert RankingConfig.objects.count() == before


def test_owner_can_edit_and_the_hash_changes() -> None:
    """Editing in place updates the formula and the hash."""
    config = _formula_config()
    old_hash = config.config_hash
    url = reverse("rankings:edit_formula", args=[config.slug])
    client = _login(config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    assert client.get(url).status_code == 200
    response = client.post(url, _options(formula="pts_test"))
    assert response.status_code == 302
    config.refresh_from_db()
    assert config.formula == "pts_test"
    assert config.config_hash != old_hash


def test_only_the_owner_may_edit() -> None:
    """Other members and staff get 403 and cannot change the formula."""
    config = _formula_config()
    url = reverse("rankings:edit_formula", args=[config.slug])
    for user in (UserFactory.create(), UserFactory.create(staff=True)):
        client = _login(user)
        assert client.get(url).status_code == 403
        assert client.post(url, _options(formula="pts_test")).status_code == 403
    config.refresh_from_db()
    assert config.formula == FORMULA


def test_anonymous_cannot_edit() -> None:
    """Signed-out visitors are sent to sign in."""
    config = _formula_config()
    url = reverse("rankings:edit_formula", args=[config.slug])
    assert Client().get(url).status_code == 302


def test_weighted_ranking_is_not_a_formula_ranking() -> None:
    """The formula editor 404s for a weighted ranking; the kind never changes."""
    config = RankingConfigFactory.create()
    url = reverse("rankings:edit_formula", args=[config.slug])
    assert _login(config.owner).get(url).status_code == 404  # ty: ignore[invalid-argument-type]  # factory owner is set


def test_weighted_builder_sends_a_formula_ranking_to_its_editor() -> None:
    """``/rankings/<slug>/edit/`` redirects a formula ranking to the formula editor."""
    config = _formula_config()
    client = _login(config.owner)  # ty: ignore[invalid-argument-type]  # factory owner is set
    edit = reverse("rankings:edit", args=[config.slug])
    expected = reverse("rankings:edit_formula", args=[config.slug])
    assert client.get(edit)["Location"] == expected
    assert client.post(edit, {})["Location"] == expected


def test_preview_endpoint_swaps_in_the_top_teams() -> None:
    """A valid post gives the rows; a bad formula gives the message."""
    build_ranking()
    client = _login(UserFactory.create())
    good = client.post(PREVIEW, _options(title=""))
    assert good.status_code == 200
    assert "Alpha" in good.content.decode()
    bad = client.post(PREVIEW, _options(formula="a ** b"))
    assert "Unexpected" in bad.content.decode()


def test_preview_does_not_save() -> None:
    """Previewing never creates a ranking."""
    build_ranking()
    before = RankingConfig.objects.count()
    _login(UserFactory.create()).post(PREVIEW, _options())
    assert RankingConfig.objects.count() == before


def test_gallery_links_to_the_formula_builder() -> None:
    """The rankings page offers the new builder."""
    response = _login(UserFactory.create()).get(reverse("rankings:index"))
    assert reverse("rankings:new_formula") in response.content.decode()


def test_each_option_field_is_rendered_once() -> None:
    """The game filters and recency show once, in their own sections (#454)."""
    client = _login(UserFactory.create())
    html = client.get(NEW).content.decode()
    for name in ("fbs_opponents_only", "last_n_games", "recency_half_life_weeks"):
        assert html.count(f'id="id_{name}"') == 1
