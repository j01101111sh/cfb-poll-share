"""Tests for the head-to-head matchup service and page (E11-04)."""

from datetime import timedelta
from typing import cast

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from core.tests.support.layout import squash
from predictions.models import Pick
from predictions.services.classify import make_predictive
from predictions.tests.factories import PredictiveModelFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Team, TeamSeasonStat
from stats.services import matchup_page
from stats.services.matchup_page import build_matchup
from stats.services.profile_links import matchup_url
from stats.services.team_codes import team_path
from stats.tests.factories import SeasonFactory, TeamSeasonFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

YARDS, TURNOVERS = GAME_LEVEL_KEYS
WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
AFTER_WEEK_1 = week_start(2)


@pytest.fixture(autouse=True)
def bar_stats(monkeypatch: pytest.MonkeyPatch) -> None:
    """Show only the two fixture stats: yards (higher wins), turnovers (lower wins)."""
    monkeypatch.setattr(matchup_page, "PERCENTILE_STAT_KEYS", (YARDS, TURNOVERS))


def _world() -> Fixture:
    """Rank Alpha over Bravo over Charlie and play week 1 for all three."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), WEEK_1)
    return fixture


def _owner(fixture: Fixture) -> User:
    """Return the member who owns the fixture's ranking."""
    owner = fixture.config.owner
    assert owner is not None
    return cast("User", owner)


def _ids(fixture: Fixture, a: str, b: str) -> dict[str, str]:
    """Return the query string choosing teams ``a`` and ``b``."""
    return {
        "team": str(fixture.teams[a].team_id),
        "vs": str(fixture.teams[b].team_id),
    }


def _login(client: Client, **traits: bool) -> User:
    """Sign ``client`` in as a new user with ``traits`` and return the user."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return user


def test_stronger_side_follows_polarity() -> None:
    """Fewer turnovers is stronger even though the number is smaller."""
    fixture = _world()
    matchup = build_matchup(_ids(fixture, "Alpha", "Charlie"), None)
    by_key = {bar.key: bar for bar in matchup.bars}
    assert by_key[YARDS].stronger == "a"
    assert by_key[TURNOVERS].stronger == "a"
    turnovers = by_key[TURNOVERS].a
    assert turnovers is not None
    assert turnovers.value == "10"
    flipped = build_matchup(_ids(fixture, "Charlie", "Alpha"), None)
    assert {bar.stronger for bar in flipped.bars} == {"b"}


def test_a_tie_highlights_neither_side() -> None:
    """Equal percentiles give no stronger side."""
    fixture = _world()
    other = TeamSeasonFactory.create(season_id=SEASON)
    for stat in (fixture.points, fixture.allowed):
        TeamSeasonStat.objects.create(
            team_season=other,
            stat_definition=stat,
            value=TeamSeasonStat.objects.get(
                team_season=fixture.teams["Alpha"], stat_definition=stat
            ).value,
        )
    matchup = build_matchup(
        {"team": str(fixture.teams["Alpha"].team_id), "vs": str(other.team_id)}, None
    )
    assert matchup.bars
    assert {bar.stronger for bar in matchup.bars} == {None}


@pytest.mark.parametrize(
    ("params", "problem"),
    [
        ({}, "Pick two teams"),
        ({"team": "999999", "vs": "888888"}, "Pick two teams"),
    ],
)
def test_missing_teams_give_a_prompt(params: dict[str, str], problem: str) -> None:
    """Without two known teams the page asks for them and shows no bars."""
    _world()
    matchup = build_matchup(params, None)
    assert matchup.problem is not None
    assert problem in matchup.problem
    assert matchup.bars == ()


def test_same_team_twice_is_refused() -> None:
    """A team cannot be compared with itself."""
    fixture = _world()
    matchup = build_matchup(_ids(fixture, "Alpha", "Alpha"), None)
    assert matchup.problem == "Pick two different teams."


def test_a_team_without_the_season_is_named() -> None:
    """A season one team did not play says which team has no stats."""
    fixture = _world()
    SeasonFactory.create(year=SEASON + 1)
    other = TeamSeasonFactory.create(season_id=SEASON + 1)
    matchup = build_matchup(
        {
            "team": str(fixture.teams["Alpha"].team_id),
            "vs": str(other.team_id),
            "season": str(SEASON),
        },
        None,
    )
    assert matchup.problem is not None
    assert "has no stats for 2031" in matchup.problem


def test_default_season_is_the_latest_both_teams_share() -> None:
    """With no season given, the newest season both teams have is used."""
    fixture = _world()
    later = SeasonFactory.create(year=SEASON + 1)
    alpha = fixture.teams["Alpha"].team
    bravo = fixture.teams["Bravo"].team
    TeamSeasonFactory.create(season=later, team=alpha)
    assert build_matchup(_ids(fixture, "Alpha", "Bravo"), None).season == SEASON
    TeamSeasonFactory.create(season=later, team=bravo)
    assert build_matchup(_ids(fixture, "Alpha", "Bravo"), None).season == SEASON + 1


def test_unknown_options_fall_back_to_defaults() -> None:
    """A stale shared link with junk values still opens."""
    fixture = _world()
    params = _ids(fixture, "Alpha", "Bravo") | {
        "season": "1900",
        "site": "mars",
        "model": "nope",
    }
    matchup = build_matchup(params, None)
    assert matchup.season == SEASON
    assert [s.value for s in matchup.sites if s.selected] == ["neutral"]
    assert matchup.projection is None


def test_projection_is_an_unlocked_preview_that_stores_nothing() -> None:
    """The forecast uses games before now and leaves no pick or lock behind."""
    fixture = _world()
    user = _owner(fixture)
    model = make_predictive(user, fixture.config)
    params = _ids(fixture, "Alpha", "Charlie") | {"model": model.slug}
    with frozen_clock(AFTER_WEEK_1):
        matchup = build_matchup(params, user)
    assert matchup.projection is not None
    result = matchup.projection.result
    assert result.margin_a is not None
    assert result.margin_a > 0
    assert result.win_probability_a is not None
    assert result.win_probability_a > 0.5
    headline = matchup.projection.headline or ""
    assert headline.startswith(fixture.teams["Alpha"].team.school + " by ")
    assert not Pick.objects.exists()
    model.refresh_from_db()
    assert model.first_locked_at is None
    assert model.k is None


def test_projection_ignores_games_after_now() -> None:
    """Before week 1 is played no team is scored, so there is no forecast."""
    fixture = _world()
    user = _owner(fixture)
    model = make_predictive(user, fixture.config)
    params = _ids(fixture, "Alpha", "Charlie") | {"model": model.slug}
    with frozen_clock(week_start(1) - timedelta(days=1)):
        matchup = build_matchup(params, user)
    assert matchup.projection is not None
    assert matchup.projection.headline is None
    assert matchup.projection_problem is not None
    assert "cannot score" in matchup.projection_problem


def test_home_field_toggle_moves_the_margin() -> None:
    """Home field helps the home team; a neutral site gives neither team the edge."""
    fixture = _world()
    user = _owner(fixture)
    model = make_predictive(user, fixture.config)
    margins: dict[str, float] = {}
    with frozen_clock(AFTER_WEEK_1):
        for site in ("neutral", "a-home", "b-home"):
            params = _ids(fixture, "Alpha", "Charlie") | {
                "model": model.slug,
                "site": site,
            }
            result = build_matchup(params, user).projection
            assert result is not None
            assert result.result.margin_a is not None
            margins[site] = result.result.margin_a
    hfa = model.hfa_points
    assert margins["a-home"] == pytest.approx(margins["neutral"] + hfa)
    assert margins["b-home"] == pytest.approx(margins["neutral"] - hfa)


def test_model_pickers_list_only_own_live_models() -> None:
    """Another member's model and a retired one are not offered."""
    fixture = _world()
    user = UserFactory.create()
    mine = PredictiveModelFactory.create(owner=user, name="Mine")
    PredictiveModelFactory.create(owner=user, name="Old", retired_at=timezone.now())
    PredictiveModelFactory.create(name="Theirs")
    matchup = build_matchup(_ids(fixture, "Alpha", "Bravo"), user)
    assert [m.slug for m in matchup.models] == [mine.slug]


def test_a_model_opened_by_link_is_usable_and_listed() -> None:
    """Any signed-in member may project with a model they were linked to."""
    fixture = _world()
    model = make_predictive(_owner(fixture), fixture.config)
    viewer = UserFactory.create()
    params = _ids(fixture, "Alpha", "Bravo") | {"model": model.slug}
    with frozen_clock(AFTER_WEEK_1):
        matchup = build_matchup(params, viewer)
    assert matchup.projection is not None
    assert [m.slug for m in matchup.models] == [model.slug]


def _url() -> str:
    """Return the matchup page URL."""
    return reverse("stats:matchup")


@pytest.mark.parametrize("who", ["owner", "other", "staff", "anonymous"])
def test_everyone_can_view_the_comparison(client: Client, who: str) -> None:
    """The stats are public: owner, other user, staff and anonymous all see them."""
    fixture = _world()
    if who != "anonymous":
        _login(client, is_staff=who == "staff")
    response = client.get(_url(), _ids(fixture, "Alpha", "Bravo"))
    assert response.status_code == 200
    assert b"Alpha" in response.content


def test_anonymous_visitor_is_offered_sign_in_not_a_projection(client: Client) -> None:
    """A model in the link gives anonymous visitors a sign-in prompt only."""
    fixture = _world()
    model = PredictiveModelFactory.create(config_snapshot={"v": 1, "components": []})
    html = squash(
        client.get(
            _url(), _ids(fixture, "Alpha", "Bravo") | {"model": model.slug}
        ).content.decode()
    )
    assert "Sign in" in html
    assert "Unlocked preview" not in html
    assert "Project with a predictive model" not in html


def test_page_labels_the_projection_and_stacks_at_360(client: Client) -> None:
    """The projection says it is an unlocked preview; the bars grid is one column first."""
    fixture = _world()
    user = _owner(fixture)
    model = make_predictive(user, fixture.config)
    with frozen_clock(AFTER_WEEK_1):
        # Sign in under the frozen clock, or the session is long expired.
        client.login(username=user.username, password=DEFAULT_PASSWORD)
        html = squash(
            client.get(
                _url(), _ids(fixture, "Alpha", "Charlie") | {"model": model.slug}
            ).content.decode()
        )
    assert "Unlocked preview, not a pick" in html
    assert "grid grid-cols-1 gap-2 sm:grid-cols-2" in html
    assert "Stronger" in html
    # The label sits on the brand-soft tint, so it must not use brand-ink (#518).
    assert "text-brand-ink" not in html
    assert "border-brand-ink" not in html
    assert "style=" not in html


def test_url_round_trips_the_choices(client: Client) -> None:
    """The form holds both teams and every option, so the URL can be shared."""
    fixture = _world()
    user = _owner(fixture)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    model = make_predictive(user, fixture.config)
    params = _ids(fixture, "Alpha", "Bravo") | {
        "season": str(SEASON),
        "site": "a-home",
        "model": model.slug,
    }
    html = squash(client.get(_url(), params).content.decode())
    alpha = fixture.teams["Alpha"].team_id
    assert f'<option value="{alpha}" selected>' in html
    assert '<option value="a-home" selected>' in html
    assert f'<option value="{model.slug}" selected>' in html
    assert 'method="get"' in html


def test_profile_link_prefills_team_a(client: Client) -> None:
    """The team profile's compare link opens the page with that team chosen."""
    fixture = _world()
    team_id = fixture.teams["Alpha"].team_id
    href = matchup_url(team_id)
    assert href == f"{_url()}?team={team_id}"
    html = client.get(href).content.decode()
    assert f'<option value="{team_id}" selected>' in squash(html)
    profile = client.get(team_path(Team.objects.get(pk=team_id)))
    assert href in profile.content.decode()
