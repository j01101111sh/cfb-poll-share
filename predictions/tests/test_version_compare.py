"""Tests for comparing two models or two versions of one model (#600)."""

from typing import Any, cast

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import ExclusionReason, PredictiveModel
from predictions.services.classify import hash_snapshot
from predictions.services.version_compare import (
    compare_models,
    matched_subset,
    recipe_diff,
)
from predictions.tests.factories import (
    GradeResultFactory,
    PickFactory,
    PredictiveModelFactory,
)
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _snapshot(**components: str) -> dict[str, Any]:
    """Return a recipe snapshot weighting each named stat."""
    return {
        "v": 1,
        "normalization": "zscore",
        "components": [
            {"stat": stat, "weight": weight, "higher_is_better": True}
            for stat, weight in components.items()
        ],
    }


def _model(**fields: object) -> PredictiveModel:
    """Create a model with a recipe snapshot."""
    snapshot = cast("dict[str, Any]", fields.pop("config_snapshot", None)) or _snapshot(
        **{"team.a": "1"}
    )
    return PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot), **fields
    )


def _grade(
    model: PredictiveModel, game: object, correct: bool, **fields: object
) -> None:
    """Grade ``model``'s pick on ``game``."""
    pick = PickFactory.create(model=model, game=game)
    GradeResultFactory.create(pick=pick, su_correct=correct, **fields)


def test_the_diff_lists_added_removed_and_reweighted_stats() -> None:
    """Stats are matched by key, so only real changes show."""
    a = _model(
        config_snapshot=_snapshot(**{"team.a": "1", "team.b": "2", "team.c": "1"})
    )
    b = _model(
        config_snapshot=_snapshot(**{"team.a": "1", "team.b": "3", "team.d": "1"})
    )
    diff = recipe_diff(a, b)
    by_stat = {c.stat: c for c in diff.components}
    assert by_stat["team.b"].kind == "weight"
    assert (by_stat["team.b"].before, by_stat["team.b"].after) == ("2", "3")
    assert by_stat["team.c"].kind == "removed"
    assert by_stat["team.d"].kind == "added"
    assert "team.a" not in by_stat
    assert not diff.identical


def test_the_diff_lists_changed_options_and_parameters() -> None:
    """A changed option or margin parameter shows with before and after."""
    first = _snapshot(**{"team.a": "1"})
    second = {**first, "missing_policy": "average"}
    a = _model(config_snapshot=first, hfa_points=2.5)
    b = _model(config_snapshot=second, hfa_points=3.0)
    labels = {o.label: (o.before, o.after) for o in recipe_diff(a, b).options}
    assert labels["missing policy"] == ("-", "average")
    assert labels["home-field advantage"] == ("2.5", "3")


def test_identical_recipes_have_no_diff() -> None:
    """Two forks with the same recipe and parameters are identical."""
    a, b = _model(), _model()
    assert recipe_diff(a, b).identical


def test_the_matched_subset_uses_only_games_both_graded() -> None:
    """Games only one model graded, or excluded, are left out of both sides."""
    a, b = _model(), _model()
    both_right, split, only_a = (GameFactory.create() for _ in range(3))
    _grade(a, both_right, True, brier=0.1, abs_margin_error=2.0)
    _grade(b, both_right, True, brier=0.2, abs_margin_error=4.0)
    _grade(a, split, True)
    _grade(b, split, False)
    _grade(a, only_a, True)
    excluded = GameFactory.create()
    _grade(a, excluded, True)
    pick = PickFactory.create(model=b, game=excluded)
    GradeResultFactory.create(
        pick=pick,
        su_correct=None,
        exclusion_reason=ExclusionReason.VOIDED,
        brier=None,
        log_loss=None,
        abs_margin_error=None,
        home_points=None,
        away_points=None,
        actual_margin=None,
    )
    matched = matched_subset(a, b)
    assert matched.games == 2
    assert (matched.a_correct, matched.b_correct) == (2, 1)
    assert matched.disagreements == 1
    assert matched.a_won_disagreements == 1
    assert matched.b_won_disagreements == 0
    assert matched.a_brier == pytest.approx((0.1 + 0.07) / 2)
    assert matched.b_brier == pytest.approx((0.2 + 0.07) / 2)
    assert matched.a_margin_error == pytest.approx((2.0 + 1.5) / 2)
    assert matched.a_rate == 1.0
    assert matched.b_rate == 0.5


def test_vegas_rows_need_the_same_call_on_both_sides() -> None:
    """The shared Vegas baseline counts only where both copied the same outcome."""
    a, b = _model(), _model()
    same, differ = GameFactory.create(), GameFactory.create()
    _grade(a, same, True, vegas_favorite_won=True)
    _grade(b, same, False, vegas_favorite_won=True)
    _grade(a, differ, True, vegas_favorite_won=True)
    _grade(b, differ, True, vegas_favorite_won=False)
    matched = matched_subset(a, b)
    assert matched.vegas_games == 1
    assert (matched.a_vegas_correct, matched.b_vegas_correct) == (1, 0)
    assert matched.vegas_correct == 1


def test_compare_models_reads_stored_grades_only() -> None:
    """The comparison carries both scorecards and a matched subset."""
    a, b = _model(), _model()
    comparison = compare_models(a, b)
    assert comparison.matched.games == 0
    assert comparison.card_a.graded == comparison.card_b.graded == 0
    assert len(comparison.baseline_rows) == 3
    assert len(comparison.metric_rows) == 3


def _login(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def test_the_page_shows_both_models_and_the_diff() -> None:
    """The owner, another member and staff all read the comparison."""
    a = _model(config_snapshot=_snapshot(**{"team.a": "1"}))
    b = _model(config_snapshot=_snapshot(**{"team.a": "2"}))
    game = GameFactory.create()
    _grade(a, game, True)
    _grade(b, game, False)
    url = reverse("predictions:model-compare")
    for user in (a.owner, UserFactory.create(), UserFactory.create(is_staff=True)):
        response = _login(user).get(url, {"a": a.slug, "b": b.slug})
        body = response.content.decode()
        assert response.status_code == 200
        assert "On the games both graded" in body
        assert "weight 1 to 2" in body


def test_anonymous_visitors_sign_in_first() -> None:
    """A signed-out request is redirected."""
    assert Client().get(reverse("predictions:model-compare")).status_code == 302


def test_an_unknown_slug_shows_a_message() -> None:
    """A slug that names nothing is reported, not an error page."""
    a = _model()
    response = _login(a.owner).get(
        reverse("predictions:model-compare"), {"a": a.slug, "b": "nope"}
    )
    assert response.status_code == 200
    assert "No model has the link name given for model B" in response.content.decode()


def test_the_model_page_links_to_the_comparison() -> None:
    """Each other version in the lineage offers a compare link."""
    first = _model(base_slug="line", version=1, slug="line-v1")
    second = _model(base_slug="line", version=2, slug="line-v2", owner=first.owner)
    page = _login(first.owner).get(
        reverse("predictions:model", args=[second.slug]) + "?tab=versions"
    )
    assert "compare with this page" in page.content.decode()
