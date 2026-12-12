"""Tests for the weekly slate service and page (#491)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PickStatus, PredictiveModel
from predictions.services.weekly_slate import (
    VIEW_DISAGREEMENTS,
    build_slate,
    default_week,
)
from predictions.tests.factories import PickFactory, PredictiveModelFactory
from rankings.models import Visibility
from stats.models import Game, SeasonType
from stats.tests.factories import BettingLineFactory, GameFactory, SeasonFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

KICKOFF = datetime(2025, 9, 6, 19, 30, tzinfo=UTC)
NOW = datetime(2025, 9, 5, 12, 0, tzinfo=UTC)


def _game(**fields: object) -> Game:
    """Create an unplayed week 2 game in 2025."""
    values: dict[str, object] = {
        "season": SeasonFactory.create(year=2025),
        "week": 2,
        "start_date": KICKOFF,
    }
    values.update(fields)
    return GameFactory.create(**values)


def _model(
    owner: User | None = None, visibility: str = Visibility.INSTANCE_PUBLIC
) -> PredictiveModel:
    """Create a model with the given visibility."""
    return PredictiveModelFactory.create(
        owner=owner or UserFactory.create(), visibility=visibility
    )


def _login(client: Client, user: User) -> None:
    """Sign ``client`` in as ``user``."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)


def test_only_visible_models_appear() -> None:
    """Another member's link-only model never shows; the viewer's own does."""
    game = _game()
    viewer = UserFactory.create()
    public = _model()
    own_hidden = _model(viewer, Visibility.LINK_ONLY)
    other_hidden = _model(visibility=Visibility.LINK_ONLY)
    for model in (public, own_hidden, other_hidden):
        PickFactory.create(model=model, game=game)
    [row] = build_slate(viewer, 2025, 2, now=NOW).games
    assert {p.model.pk for p in row.picks} == {public.pk, own_hidden.pk}


def test_voided_and_no_pick_rows_are_left_out() -> None:
    """A voided pick or a no-pick row is not a pick on the slate."""
    game = _game()
    model = _model()
    PickFactory.create(model=model, game=game, voided_at=NOW, void_reason="postponed")
    other = _model()
    PickFactory.create(
        model=other,
        game=game,
        status=PickStatus.NO_PICK,
        no_pick_reason="home_unscored",
        margin=None,
        pick_home=None,
        home_win_probability=None,
    )
    [row] = build_slate(UserFactory.create(), 2025, 2, now=NOW).games
    assert row.picks == ()


def test_game_without_a_lock_shows_no_picks() -> None:
    """A game nobody has locked is listed with no picks, never a forecast."""
    _game()
    _model()
    [row] = build_slate(UserFactory.create(), 2025, 2, now=NOW).games
    assert row.picks == ()
    assert not row.disagreement


def test_split_and_vegas_dissent_flags() -> None:
    """A 2-1 split is a disagreement; a lone pick against Vegas is too."""
    split_game = _game()
    for pick_home in (True, True, False):
        PickFactory.create(model=_model(), game=split_game, pick_home=pick_home)
    vegas_game = _game(season=split_game.season)
    BettingLineFactory.create(
        game=vegas_game, spread=Decimal("-7.0"), fetched_at=NOW
    )  # home favored
    PickFactory.create(model=_model(), game=vegas_game, pick_home=False)
    agree_game = _game(season=split_game.season)
    BettingLineFactory.create(game=agree_game, spread=Decimal("-7.0"), fetched_at=NOW)
    PickFactory.create(model=_model(), game=agree_game, pick_home=True)
    viewer = UserFactory.create()
    rows = {r.game.pk: r for r in build_slate(viewer, 2025, 2, now=NOW).games}
    assert rows[split_game.pk].split
    assert rows[vegas_game.pk].against_vegas
    assert not rows[agree_game.pk].disagreement
    only = build_slate(viewer, 2025, 2, view=VIEW_DISAGREEMENTS, now=NOW)
    assert {r.game.pk for r in only.games} == {split_game.pk, vegas_game.pk}
    assert only.total_games == 3


def test_line_fetched_after_now_is_ignored() -> None:
    """The Vegas line shown is the one known before now or kickoff."""
    game = _game()
    BettingLineFactory.create(game=game, fetched_at=datetime(2025, 9, 7, tzinfo=UTC))
    [row] = build_slate(UserFactory.create(), 2025, 2, now=NOW).games
    assert row.vegas_favorite is None


def test_recap_marks_results_and_swings() -> None:
    """A final game marks picks right or wrong and counts a split result."""
    game = _game(completed=True, home_points=30, away_points=20)
    right, wrong = _model(), _model()
    PickFactory.create(model=right, game=game, pick_home=True)
    PickFactory.create(model=wrong, game=game, pick_home=False)
    slate = build_slate(UserFactory.create(), 2025, 2, now=NOW)
    [row] = slate.games
    assert row.winner_home is True
    assert row.swung
    assert slate.swing_games == (row,)
    records = {r.model.pk: (r.correct, r.wrong) for r in slate.records}
    assert records == {right.pk: (1, 0), wrong.pk: (0, 1)}


def test_cancelled_games_and_other_weeks_are_left_out() -> None:
    """Only this week's games that are still on appear."""
    game = _game()
    _game(season=game.season, cancelled=True)
    _game(season=game.season, week=3)
    _game(season=game.season, season_type=SeasonType.POSTSEASON)
    slate = build_slate(UserFactory.create(), 2025, 2, now=NOW)
    assert [r.game.pk for r in slate.games] == [game.pk]


def test_default_week_is_next_unfinished_else_last() -> None:
    """Open the next week with a game still to play, else the latest week."""
    game = _game()
    _game(season=game.season, week=5, start_date=datetime(2025, 10, 1, tzinfo=UTC))
    regular = SeasonType.REGULAR.value
    assert default_week(2025, regular, now=NOW) == 2
    assert default_week(2025, regular, now=datetime(2025, 12, 1, tzinfo=UTC)) == 5
    assert default_week(2024, regular, now=NOW) == 1


def test_page_requires_sign_in() -> None:
    """Anonymous visitors are sent to sign in."""
    _game()
    response = Client().get(reverse("predictions:week", kwargs={"week": 2}))
    assert response.status_code == 302


@pytest.mark.parametrize("role", ["owner", "other", "staff"])
def test_page_hides_link_only_model_from_others(role: str) -> None:
    """Only the owner of a link-only model sees its picks; staff do not."""
    game = _game()
    owner = UserFactory.create()
    model = _model(owner, Visibility.LINK_ONLY)
    PickFactory.create(model=model, game=game)
    viewer = {
        "owner": owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(is_staff=True),
    }[role]
    client = Client()
    _login(client, viewer)
    response = client.get(
        reverse("predictions:week", kwargs={"week": 2}) + "?season=2025"
    )
    assert response.status_code == 200
    assert (model.name in response.content.decode()) is (role == "owner")


def test_page_shows_public_pick_and_game_link() -> None:
    """A public model's pick shows, linking to the game page."""
    game = _game()
    model = _model()
    PickFactory.create(model=model, game=game)
    client = Client()
    _login(client, UserFactory.create())
    html = client.get(
        reverse("predictions:week", kwargs={"week": 2}) + "?season=2025"
    ).content.decode()
    assert model.name in html
    assert reverse("stats:game-page", kwargs={"pk": game.pk}) in html


def test_week_now_redirects_to_a_week() -> None:
    """The bare slate URL redirects to a week page."""
    _game()
    client = Client()
    _login(client, UserFactory.create())
    response = client.get(reverse("predictions:week-now") + "?season=2025")
    assert response.status_code == 302
    assert response["Location"].startswith("/predictions/week/")
