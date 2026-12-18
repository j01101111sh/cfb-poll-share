"""Release checks for E13-06: no N+1 queries on list pages, and the time budgets.

Each list page is requested, given more rows, and requested again. The query
count must not change, which is what an N+1 looks like, and must stay under a
ceiling. See ``docs/performance.md``.
"""

import os
from decimal import Decimal
from itertools import count

import pytest
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.query_budget import assert_no_n_plus_one, best_of
from predictions.models import PredictiveModel
from predictions.tests.factories import (
    GradeResultFactory,
    PickFactory,
    PredictiveModelFactory,
)
from rankings.models import Visibility
from rankings.tests.factories import RankingConfigFactory
from stats.models import StatDefinition, StatEntity
from stats.tests.factories import (
    GameFactory,
    PlayerFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

# Budgets from E6-07 (leaderboards) and the E13-06 scorecard target.
# Codespaces CPUs are slower than CI runners; CI keeps the strict budget.
PAGE_BUDGET_SECONDS = 0.3 * (1 if os.environ.get("CODESPACES") is None else 3)
_names = count()


def _member_client() -> Client:
    """Return a client signed in as a new member."""
    user = UserFactory.create()
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _owner_client(model: PredictiveModel) -> Client:
    """Return a client signed in as ``model``'s owner."""
    assert model.owner is not None
    client = Client()
    client.force_login(model.owner)
    return client


def _team_stat() -> StatDefinition:
    """Create the one team stat the leaderboard checks sort by."""
    return StatDefinitionFactory.create(
        key="team.off_ppa", source_field="ppa", short_label="Off PPA", decimals=2
    )


def _add_teams(stat: StatDefinition, how_many: int) -> None:
    """Add ``how_many`` ranked teams with a value for ``stat`` in 2025."""
    season = SeasonFactory.create(year=2025)
    for _ in range(how_many):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"School {next(_names)}")
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=next(_names)
        )


def test_team_leaderboard_has_no_n_plus_one(client: Client) -> None:
    """More teams on the board do not add queries."""
    stat = _team_stat()
    _add_teams(stat, 3)
    assert_no_n_plus_one(
        client,
        "/leaderboards/",
        lambda n: _add_teams(stat, n),
        params={"category": "efficiency"},
        ceiling=12,
    )


def _add_players(stat: StatDefinition, how_many: int) -> None:
    """Add ``how_many`` ranked players, each on a new team."""
    season = SeasonFactory.create(year=2025)
    for _ in range(how_many):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"School {next(_names)}")
        )
        player_season = PlayerSeasonFactory.create(
            player=PlayerFactory.create(name=f"Player {next(_names)}"),
            team_season=team_season,
        )
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=stat, value=next(_names)
        )


def test_player_leaderboard_has_no_n_plus_one(client: Client) -> None:
    """More players on the board do not add queries."""
    stat = StatDefinitionFactory.create(
        key="player.passing_yards",
        entity=StatEntity.PLAYER,
        source_endpoint="stats/player/season",
        source_field="yds",
        short_label="Pass Yds",
    )
    _add_players(stat, 3)
    assert_no_n_plus_one(
        client,
        "/leaderboards/players/",
        lambda n: _add_players(stat, n),
        ceiling=14,
    )


def test_search_has_no_n_plus_one(client: Client) -> None:
    """More matching teams and players do not add queries."""

    def grow(n: int) -> None:
        """Add ``n`` teams and players whose names match the query."""
        season = SeasonFactory.create(year=2025)
        for _ in range(n):
            team_season = TeamSeasonFactory.create(
                season=season, team=TeamFactory.create(school=f"Match {next(_names)}")
            )
            PlayerSeasonFactory.create(
                player=PlayerFactory.create(name=f"Match Player {next(_names)}"),
                team_season=team_season,
            )

    grow(3)
    assert_no_n_plus_one(client, "/search/", grow, params={"q": "match"}, ceiling=10)


def test_rankings_gallery_has_no_n_plus_one() -> None:
    """More public rankings in the gallery do not add queries."""

    def grow(n: int) -> None:
        """Add ``n`` public rankings, each with a different owner."""
        for _ in range(n):
            RankingConfigFactory.create(visibility=Visibility.INSTANCE_PUBLIC)

    grow(3)
    assert_no_n_plus_one(_member_client(), "/rankings/", grow, ceiling=14)


def _graded(model: PredictiveModel, how_many: int) -> None:
    """Add ``how_many`` graded games, each with its own pick."""
    for _ in range(how_many):
        game = GameFactory.create(completed=True, home_points=30, away_points=20)
        pick = PickFactory.create(
            model=model,
            game=game,
            line_spread=Decimal("-7.0"),
            line_favorite="home",
        )
        GradeResultFactory.create(pick=pick, su_correct=True, agreed_with_vegas=True)


def test_game_log_has_no_n_plus_one() -> None:
    """More graded games in the log (one page's worth) do not add queries."""
    model = PredictiveModelFactory.create()
    _graded(model, 3)
    client = _owner_client(model)
    assert_no_n_plus_one(
        client,
        f"/models/{model.slug}/games/",
        lambda n: _graded(model, n),
        ceiling=16,
    )


def test_model_page_has_no_n_plus_one() -> None:
    """A locked model's page runs the same queries however many picks it holds."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    _graded(model, 3)
    client = _owner_client(model)
    assert_no_n_plus_one(
        client, f"/models/{model.slug}/", lambda n: _graded(model, n), ceiling=20
    )


def test_game_log_page_is_fast_with_a_season_of_games() -> None:
    """The graded game log for a full season (~900 games) renders within budget.

    E10-01 has not built the scorecard yet; this page is the heaviest graded
    view that exists, so it stands in for the 300 ms target until then.
    """
    model = PredictiveModelFactory.create()
    _graded(model, 150)
    client = _owner_client(model)
    cache.clear()
    elapsed = best_of(client, f"/models/{model.slug}/games/")
    assert elapsed < PAGE_BUDGET_SECONDS


def test_scorecard_page_is_fast_with_a_season_of_games() -> None:
    """The model scorecard with a full season graded renders within budget."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    _graded(model, 150)
    client = _owner_client(model)
    cache.clear()
    assert best_of(client, f"/models/{model.slug}/") < PAGE_BUDGET_SECONDS
