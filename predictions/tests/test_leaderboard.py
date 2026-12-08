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
    SORT_VS_VEGAS,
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
    vegas: tuple[int, int, int] = (0, 0, 0),
) -> None:
    """Give ``model`` a season summary; ``vegas`` is (matched, model right, Vegas right)."""
    ModelSeasonSummaryFactory.create(
        model=model,
        season=SeasonFactory.create(year=year),
        graded=graded,
        su_correct=right,
        close_graded=close,
        close_su_correct=close_right,
        vegas_games=vegas[0],
        vegas_model_correct=vegas[1],
        vegas_baseline_correct=vegas[2],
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


def test_vs_vegas_is_model_minus_favorite_on_matched_games() -> None:
    """The gap is computed on the matched subset, not on all graded games."""
    model = _model()
    _record(model, graded=40, right=30, vegas=(20, 12, 10))
    record = build_leaderboard("2025").ranked[0].best
    assert record.vs_vegas == pytest.approx(0.1)
    assert record.vegas_games == 20


def test_vs_vegas_sort_ignores_raw_su() -> None:
    """A model with lower raw SU can lead on the Vegas gap."""
    easy, hard, none = _model(), _model(), _model()
    _record(easy, right=28, vegas=(30, 28, 27))  # +0.033, high raw SU
    _record(hard, right=18, vegas=(30, 18, 12))  # +0.2, low raw SU
    _record(none, right=30)  # no matched games
    by_su = build_leaderboard("2025").ranked
    by_vegas = build_leaderboard("2025", SORT_VS_VEGAS).ranked
    assert [r.best.model for r in by_su] == [none, easy, hard]
    assert [r.best.model for r in by_vegas] == [hard, easy, none]
    assert by_vegas[-1].best.vs_vegas is None


def test_vs_vegas_ties_fall_to_matched_n() -> None:
    """Equal gaps order by matched games, so the bigger sample leads."""
    small, big = _model(), _model()
    _record(small, vegas=(10, 6, 5))
    _record(big, vegas=(20, 12, 10))
    ranked = build_leaderboard("2025", SORT_VS_VEGAS).ranked
    assert [r.best.model for r in ranked] == [big, small]


def test_owner_best_model_follows_the_chosen_sort() -> None:
    """An owner's headline model is their best under the active ordering."""
    owner = UserFactory.create()
    raw = _model(owner, base_slug="a")
    edge = _model(owner, base_slug="b")
    _record(raw, right=28, vegas=(30, 28, 28))
    _record(edge, right=18, vegas=(30, 18, 12))
    assert build_leaderboard("2025").ranked[0].best.model == raw
    assert build_leaderboard("2025", SORT_VS_VEGAS).ranked[0].best.model == edge


def test_page_sort_param_and_matched_n_shown() -> None:
    """The page honors ?sort=vs_vegas, shows matched n, and ignores a bad value."""
    first, second = _model(name="Low Raw"), _model(name="High Raw")
    _record(first, right=18, vegas=(30, 18, 12))
    _record(second, right=28, vegas=(30, 28, 27))
    client = _client(UserFactory.create())
    url = reverse("predictions:index")
    body = client.get(url, {"season": "2025", "sort": "vs_vegas"}).content.decode()
    assert "30 matched" in body
    assert "+0.200 vs Vegas" in body
    assert body.index("Low Raw") < body.index("High Raw")
    default = client.get(url, {"season": "2025", "sort": "bogus"}).content.decode()
    assert default.index("High Raw") < default.index("Low Raw")
    sort_only = client.get(url, {"sort": "vs_vegas"}).content.decode()
    assert sort_only.index("Low Raw") < sort_only.index("High Raw")
