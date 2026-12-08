"""Tests for the group-aware predictive leaderboard (E10-04)."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PredictiveModel
from predictions.services.leaderboard import (
    ALL_SEASONS,
    build_leaderboard,
    default_season,
    season_choices,
)
from predictions.tests.factories import (
    ModelSeasonSummaryFactory,
    PredictiveModelFactory,
)
from rankings.models import Visibility
from stats.tests.factories import SeasonFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _model(owner: User | None = None, **kwargs: object) -> PredictiveModel:
    """Create a public model for ``owner``."""
    return PredictiveModelFactory.create(
        owner=owner or UserFactory.create(),
        visibility=Visibility.INSTANCE_PUBLIC,
        **kwargs,
    )


def _record(
    model: PredictiveModel,
    *,
    year: int = 2025,
    graded: int = 30,
    right: int = 20,
    close: int = 10,
    close_right: int = 5,
) -> None:
    """Give ``model`` a season summary."""
    ModelSeasonSummaryFactory.create(
        model=model,
        season=SeasonFactory.create(year=year),
        graded=graded,
        su_correct=right,
        close_graded=close,
        close_su_correct=close_right,
    )


@pytest.fixture(autouse=True)
def _threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the qualifying threshold at 25 games."""
    monkeypatch.setattr("predictions.services.leaderboard.min_graded", lambda: 25)


def test_ranks_by_su_then_close_then_graded() -> None:
    """Ties on SU fall to close-game SU, then graded n."""
    a, b, c, d = (_model() for _ in range(4))
    _record(a, graded=30, right=21, close_right=4)
    _record(b, graded=30, right=21, close_right=6)  # beats a on close SU
    _record(
        c, graded=40, right=28, close_right=6
    )  # same 0.7 SU and close as b, more games
    _record(d, graded=30, right=30, close=0, close_right=0)
    board = build_leaderboard("2025")
    assert [r.best.model for r in board.ranked] == [d, c, b, a]
    assert [r.rank for r in board.ranked] == [1, 2, 3, 4]


def test_one_row_per_owner_with_other_versions_inside() -> None:
    """An owner shows once, by their best model, with the rest as other versions."""
    owner = UserFactory.create()
    low = _model(owner, base_slug="m", version=1)
    high = _model(owner, base_slug="m", version=2)
    _record(low, right=15)
    _record(high, right=25)
    board = build_leaderboard("2025")
    assert len(board.ranked) == 1
    assert board.ranked[0].best.model == high
    assert [o.model for o in board.ranked[0].others] == [low]


def test_below_threshold_is_provisional() -> None:
    """A model under the threshold is listed as provisional, not ranked."""
    ranked, thin = _model(), _model()
    _record(ranked, graded=30)
    _record(thin, graded=24, right=24)
    board = build_leaderboard("2025")
    assert [r.best.model for r in board.ranked] == [ranked]
    assert [r.best.model for r in board.provisional] == [thin]


def test_owner_with_a_qualifying_model_is_not_also_provisional() -> None:
    """A thin second version stays out of the provisional list."""
    owner = UserFactory.create()
    _record(_model(owner, base_slug="a"), graded=30)
    _record(_model(owner, base_slug="b"), graded=5)
    board = build_leaderboard("2025")
    assert len(board.ranked) == 1
    assert board.provisional == []


def test_link_only_models_never_appear() -> None:
    """Only instance_public models are listed."""
    hidden = PredictiveModelFactory.create(visibility=Visibility.LINK_ONLY)
    _record(hidden)
    board = build_leaderboard(ALL_SEASONS)
    assert board.ranked == []
    assert board.provisional == []
    assert season_choices() == [(ALL_SEASONS, "All seasons")]


def test_models_with_no_graded_games_are_omitted() -> None:
    """A model with an empty summary is not listed."""
    _record(_model(), graded=0, right=0, close=0, close_right=0)
    assert build_leaderboard("2025").provisional == []


def test_season_selector_and_all_seasons_total() -> None:
    """A season narrows the totals; all seasons sums them."""
    model = _model()
    _record(model, year=2024, graded=20, right=10)
    _record(model, year=2025, graded=10, right=9)
    assert build_leaderboard("2025").ranked == []  # 10 graded, provisional
    assert build_leaderboard("2025").provisional[0].best.graded == 10
    best = build_leaderboard(ALL_SEASONS).ranked[0].best
    assert (best.graded, best.su_correct) == (30, 19)
    assert default_season() == "2025"
    assert [v for v, _ in season_choices()] == [ALL_SEASONS, "2025", "2024"]


def test_deleted_owners_models_stand_alone() -> None:
    """Models whose owner was deleted are not merged into one row."""
    one = _model()
    two = _model()
    _record(one)
    _record(two)
    PredictiveModel.objects.filter(pk__in=[one.pk, two.pk]).update(owner=None)
    assert len(build_leaderboard("2025").ranked) == 2


def test_default_threshold_follows_the_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Friends instances qualify at 10 games, public ones at 25."""
    from predictions.services import leaderboard

    monkeypatch.undo()
    for profile, expected in (("friends", 10), ("public", 25)):
        monkeypatch.setenv("INSTANCE_PROFILE", profile)
        assert leaderboard.min_graded() == expected


def _client(user: User) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_page_requires_sign_in() -> None:
    """Anonymous visitors are sent to sign in."""
    assert Client().get(reverse("predictions:index")).status_code == 302


@pytest.mark.parametrize("who", ["owner", "other", "staff"])
def test_members_see_the_page_with_seasons(who: str) -> None:
    """Owner, another member and staff all see public models, never link-only ones."""
    model = _model(name="Visible Model")
    _record(model)
    _record(PredictiveModelFactory.create(name="Secret Model"))
    user = (
        model.owner if who == "owner" else UserFactory.create(is_staff=(who == "staff"))
    )
    assert user is not None
    page = _client(user).get(reverse("predictions:index"))
    assert page.status_code == 200
    body = page.content.decode()
    assert "Visible Model" in body
    assert "Secret Model" not in body
    old = _client(user).get(reverse("predictions:index"), {"season": "1999"})
    assert old.status_code == 200  # a stale season falls back, not an error
    assert "Visible Model" in old.content.decode()


def test_partial_swap_renders_tables_only() -> None:
    """An htmx swap returns the tables without the page shell."""
    user = UserFactory.create()
    response = _client(user).get(
        reverse("predictions:index"), headers={"HX-Request-Type": "partial"}
    )
    assert b"<html" not in response.content
    assert b"Provisional" in response.content
