"""Tests for the weekly slate service and page (#491)."""

import re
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


def _page(viewer: User | None = None, week: int = 2, query: str = "") -> str:
    """Render the slate page as plain text with whitespace collapsed."""
    client = Client()
    _login(client, viewer or UserFactory.create())
    url = reverse("predictions:week", kwargs={"week": week})
    response = client.get(f"{url}?season=2025{query}")
    assert response.status_code == 200
    text = re.sub(r"<[^>]+>", " ", response.content.decode())
    return re.sub(r"\s+", " ", text)


def test_template_header_counts_games_and_finals() -> None:
    """The header shows the week, the season and pluralized game counts."""
    game = _game()
    _game(season=game.season, completed=True, home_points=3, away_points=0)
    text = _page()
    assert "Week 2 slate" in text
    assert "2025 · Regular season" in text
    assert "2 games, 1 final." in text


def test_template_singular_game_count() -> None:
    """One game reads "1 game", not "1 games"."""
    _game()
    assert "1 game, 0 final." in _page()


def test_template_final_score_and_kickoff() -> None:
    """A final game shows its score; an unplayed one shows its kickoff."""
    game = _game(completed=True, home_points=30, away_points=20)
    _game(season=game.season)
    text = _page(UserFactory.create(time_zone="UTC"))
    assert "Final: 20\u201330" in text
    assert "Sep 6, 19:30" in text


@pytest.mark.parametrize(
    ("spread", "expected"),
    [
        (Decimal("-7.0"), "favored (-7.00 home spread)"),
        (Decimal("3.5"), "favored (3.50 home spread)"),
        (Decimal("0.0"), "pick'em"),
        (None, "no line"),
    ],
)
def test_template_vegas_line_wording(spread: Decimal | None, expected: str) -> None:
    """The Vegas line reads favored, pick'em or no line."""
    game = _game()
    if spread is not None:
        BettingLineFactory.create(game=game, spread=spread, fetched_at=NOW)
    assert expected in _page()


def test_template_names_the_favorite() -> None:
    """The favorite is the home team for a negative spread, else the away team."""
    home_fav = _game()
    BettingLineFactory.create(game=home_fav, spread=Decimal("-7.0"), fetched_at=NOW)
    away_fav = _game(season=home_fav.season)
    BettingLineFactory.create(game=away_fav, spread=Decimal("4.0"), fetched_at=NOW)
    text = _page()
    assert f"{home_fav.home_team_season.team} favored (-7.00" in text
    assert f"{away_fav.away_team_season.team} favored (4.00" in text


def test_template_no_locked_picks_message() -> None:
    """A game with no locked pick says so and lists no models."""
    _game()
    _model()
    text = _page()
    assert "no locked picks yet" in text
    assert "Disagreement" not in text


@pytest.mark.parametrize(
    ("picks", "expected"),
    [
        ((True, True, False), "2 home, 1 away (consensus {home})"),
        ((False, False, True), "1 home, 2 away (consensus {away})"),
        ((True, False), "1 home, 1 away (tied)"),
    ],
)
def test_template_consensus_wording(picks: tuple[bool, ...], expected: str) -> None:
    """The vote count and consensus (or a tie) are spelled out."""
    game = _game()
    for pick_home in picks:
        PickFactory.create(model=_model(), game=game, pick_home=pick_home)
    expected = expected.format(
        home=game.home_team_season.team, away=game.away_team_season.team
    )
    assert expected in _page()


def test_template_disagreement_wording() -> None:
    """The disagreement line names a split, a Vegas break, or both."""
    split = _game()
    for pick_home in (True, False):
        PickFactory.create(model=_model(), game=split, pick_home=pick_home)
    text = _page()
    assert "Disagreement: models split" in text
    assert "and picks go against Vegas" not in text
    BettingLineFactory.create(game=split, spread=Decimal("-7.0"), fetched_at=NOW)
    assert "models split and picks go against Vegas" in _page()


def test_template_vegas_dissent_without_split() -> None:
    """Unanimous picks against the favorite flag Vegas only, not a split."""
    game = _game()
    BettingLineFactory.create(game=game, spread=Decimal("-7.0"), fetched_at=NOW)
    PickFactory.create(model=_model(), game=game, pick_home=False)
    text = _page()
    assert "Disagreement: picks go against Vegas" in text
    assert "Disagreement: models split" not in text


def test_template_pick_line_shows_model_margin_and_link() -> None:
    """Each pick names the model, its team, the margin and links to the model."""
    game = _game()
    model = _model()
    PickFactory.create(model=model, game=game, pick_home=True, margin=6.5)
    client = Client()
    _login(client, UserFactory.create())
    html = client.get(
        reverse("predictions:week", kwargs={"week": 2}) + "?season=2025"
    ).content.decode()
    assert reverse("predictions:model", kwargs={"slug": model.slug}) in html
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert f"{model.name} v{model.version} picks {game.home_team_season.team}" in text
    assert "(home margin 6.5)" in text


def test_template_marks_right_and_wrong_picks() -> None:
    """Graded picks are tagged Right or Wrong; ungraded ones carry no tag."""
    final = _game(completed=True, home_points=30, away_points=20)
    PickFactory.create(model=_model(), game=final, pick_home=True)
    PickFactory.create(model=_model(), game=final, pick_home=False)
    text = _page()
    assert "· Right" in text
    assert "· Wrong" in text
    other = _game(season=final.season, week=3)
    PickFactory.create(model=_model(), game=other)
    future = _page(week=3)
    assert "Right" not in future
    assert "Wrong" not in future


def test_template_recap_and_swing_section() -> None:
    """The recap lists each model's record and the games that swung."""
    game = _game(completed=True, home_points=30, away_points=20)
    right, wrong = _model(), _model()
    PickFactory.create(model=right, game=game, pick_home=True)
    PickFactory.create(model=wrong, game=game, pick_home=False)
    text = _page()
    assert "Recap" in text
    assert f"{right.name} v{right.version} : 1\u20130" in text
    assert f"{wrong.name} v{wrong.version} : 0\u20131" in text
    assert "Results that swung the standings" in text
    assert "some models were right and some were wrong." in text


def test_template_no_recap_before_games_finish() -> None:
    """With nothing final there is no recap section."""
    game = _game()
    PickFactory.create(model=_model(), game=game)
    text = _page()
    assert "Recap" not in text
    assert "swung the standings" not in text


def test_template_recap_without_swing_omits_swing_heading() -> None:
    """When every model got the result right there is no swing list."""
    game = _game(completed=True, home_points=30, away_points=20)
    PickFactory.create(model=_model(), game=game, pick_home=True)
    text = _page()
    assert "Recap" in text
    assert "swung the standings" not in text


def test_template_empty_week_message() -> None:
    """A week with no games says so."""
    assert "No games for this week." in _page(week=9)


def test_template_empty_disagreements_message() -> None:
    """The disagreements view with nothing to show explains why."""
    game = _game()
    PickFactory.create(model=_model(), game=game, pick_home=True)
    text = _page(query="&view=disagreements")
    assert "No game this week has a disagreement among the locked picks." in text
    assert "No games for this week." not in text


def test_template_week_navigation_links() -> None:
    """Previous and next links appear only where a neighbouring week exists."""
    game = _game()
    _game(season=game.season, week=1)
    _game(season=game.season, week=3)
    middle = _page(week=2)
    assert "Previous week" in middle
    assert "Next week" in middle
    assert "Previous week" not in _page(week=1)
    assert "Next week" not in _page(week=3)


def test_template_navigation_keeps_filters() -> None:
    """Week links carry the season, part and view in their query string."""
    game = _game()
    _game(season=game.season, week=3)
    client = Client()
    _login(client, UserFactory.create())
    html = client.get(
        reverse("predictions:week", kwargs={"week": 2})
        + "?season=2025&part=regular&view=disagreements"
    ).content.decode()
    assert (
        reverse("predictions:week", kwargs={"week": 3})
        + "?season=2025&amp;part=regular&amp;view=disagreements"
    ) in html
