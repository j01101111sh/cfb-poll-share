"""Tests for formula rankings: scoring, hashing, results, as-of, forking, exports."""

import csv
import io
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.exports import read_stream
from rankings.models import RankingConfig, Visibility
from rankings.services.as_of import compute_ranking_as_of
from rankings.services.compute import compute_ranking
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.ranking_results import build_results
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

# Alpha 40/10, Bravo 30/20, Charlie 20/30 on the fixture's two stats.
FORMULA = "pts_test - allowed_test"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _formula_ranking(
    formula: str = FORMULA,
    keys: tuple[str, str] = ("team.pts_test", "team.allowed_test"),
    visibility: str = Visibility.LINK_ONLY,
) -> Fixture:
    """Build the three-team fixture, then turn its ranking into a formula ranking."""
    fixture = build_ranking(keys=keys, visibility=visibility)
    fixture.config.components.all().delete()
    fixture.config.formula = formula
    fixture.config.save()
    return fixture


def _login(user: User | None) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    assert user is not None
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_formula_ranks_teams_by_value() -> None:
    """Scores are the formula's values and ranks follow them."""
    fixture = _formula_ranking()
    result = compute_ranking(fixture.config).result
    names = {ts.team_id: n for n, ts in fixture.teams.items()}
    assert [(names[s.team_id], s.rank, s.composite) for s in result.scores] == [
        ("Alpha", 1, 30.0),
        ("Bravo", 2, 10.0),
        ("Charlie", 3, -10.0),
    ]


def test_formula_result_is_cached_by_hash() -> None:
    """A second compute is served from the cache."""
    fixture = _formula_ranking()
    assert not compute_ranking(fixture.config).from_cache
    assert compute_ranking(fixture.config).from_cache


def test_hash_ignores_spelling_but_not_meaning() -> None:
    """Spacing, short names and ``1`` versus ``1.0`` keep the hash; a new formula changes it."""
    fixture = _formula_ranking("pts_test - allowed_test + 1")
    base = compute_config_hash(fixture.config)
    fixture.config.formula = "  team.pts_test-team.allowed_test+1.0 "
    assert compute_config_hash(fixture.config) == base
    fixture.config.formula = "pts_test - allowed_test + 2"
    assert compute_config_hash(fixture.config) != base


def test_weighted_ranking_hash_has_no_formula_key() -> None:
    """A weighted ranking's hash does not depend on the formula column."""
    fixture = build_ranking()
    fixture.config.refresh_from_db()  # signals refreshed the hash after the components
    before = fixture.config.config_hash
    fixture.config.save()
    assert fixture.config.config_hash == before
    assert not fixture.config.is_algebraic


def test_missing_policy_applies_to_the_formula_value() -> None:
    """A team that cannot be scored is left out, or filled in by the setting."""
    fixture = _formula_ranking("pts_test / (allowed_test - 20)")  # Bravo divides by 0
    result = compute_ranking(fixture.config).result
    assert len(result.scores) == 2
    assert len(result.excluded) == 1
    fixture.config.missing_policy = "worst"
    fixture.config.save()
    worst = compute_ranking(fixture.config).result
    assert len(worst.scores) == 3
    assert [s.imputed for s in worst.scores if s.imputed] == [("formula",)]


def test_results_show_the_stats_the_formula_reads() -> None:
    """The results carry the formula, input columns and each team's inputs."""
    fixture = _formula_ranking()
    results = build_results(fixture.config)
    assert results.formula == "(team.pts_test - team.allowed_test)"
    assert [i.key for i in results.inputs] == ["team.pts_test", "team.allowed_test"]
    assert results.components == ()
    assert results.rows[0].team == "Alpha"
    assert results.rows[0].inputs == {"team.pts_test": 40.0, "team.allowed_test": 10.0}


def test_formula_scoring_uses_a_constant_number_of_queries() -> None:
    """More teams do not mean more queries."""
    fixture = _formula_ranking()
    with CaptureQueriesContext(connection) as small:
        compute_ranking(fixture.config, use_cache=False)
    from stats.tests.factories import (
        TeamFactory,
        TeamSeasonFactory,
        TeamSeasonStatFactory,
    )

    for n in range(30):
        team_season = TeamSeasonFactory.create(
            season_id=SEASON, team=TeamFactory.create(school=f"Extra {n}")
        )
        for stat in (fixture.points, fixture.allowed):
            TeamSeasonStatFactory.create(
                team_season=team_season, stat_definition=stat, value=n
            )
    with CaptureQueriesContext(connection) as large:
        compute_ranking(fixture.config, use_cache=False)
    assert len(large) == len(small) <= 6


def test_detail_page_shows_the_formula_and_stat_columns(client: Client) -> None:
    """The owner's page lists the formula text and a column per stat."""
    fixture = _formula_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    url = reverse("rankings:detail", args=[fixture.config.slug])
    response = _login(fixture.config.owner).get(f"{url}?tab=recipe")
    results = _login(fixture.config.owner).get(url)
    html = response.content.decode() + results.content.decode()
    assert response.status_code == 200
    assert "data-formula" in html
    assert FORMULA in html
    assert "Points" in html  # input column header
    assert "No stats yet" not in html


def test_export_has_input_columns() -> None:
    """The CSV carries each stat the formula reads."""
    fixture = _formula_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    response = _login(fixture.config.owner).get(
        reverse("rankings:export", args=[fixture.config.slug]) + "?format=csv"
    )
    rows = list(csv.DictReader(io.StringIO(read_stream(response))))
    assert rows[0]["input_team.pts_test"] == "40.0"
    assert rows[0]["composite"] == "30.0"
    assert "contribution_team.pts_test" not in rows[0]


def test_fork_copies_the_formula() -> None:
    """A fork keeps the formula and therefore the hash."""
    fixture = _formula_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    other = UserFactory.create()
    fork = fork_ranking(other, fixture.config)
    assert fork.formula == FORMULA
    assert fork.config_hash == fixture.config.config_hash
    assert fork.components.count() == 0


def test_as_of_uses_only_games_before_the_cutoff() -> None:
    """A later game never changes an as-of formula ranking."""
    fixture = _formula_ranking("total_yards - turnovers_lost", keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0)})
    cutoff = week_start(2)
    before = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    # A huge Charlie game on the cutoff itself and one a week later.
    add_game(fixture, 2, cutoff, {"Charlie": (9000.0, 0.0)})
    add_game(fixture, 3, cutoff + timedelta(days=7), {"Charlie": (9000.0, 0.0)})
    after = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    assert before.result is not None
    assert after.result == before.result
    assert [s.composite for s in before.result.scores] == [500.0, 399.0]
    assert before.unavailable == ()


def test_as_of_with_a_stat_that_has_no_game_level_source_scores_nothing() -> None:
    """A formula cannot drop a stat, so it lists the unavailable ones instead."""
    fixture = _formula_ranking()  # pts_test / allowed_test are not box-score stats
    add_game(fixture, 1, week_start(1), {"Alpha": (1.0, 1.0)})
    computed = compute_ranking_as_of(fixture.config, week_start(2), use_cache=False)
    assert computed.result is None
    assert set(computed.unavailable) == {"team.pts_test", "team.allowed_test"}


def test_formula_text_cannot_run_code() -> None:
    """Even a hand-edited formula column is parsed, never evaluated."""
    fixture = _formula_ranking()
    fixture.config.formula = "__import__('os').getcwd()"
    from rankings.services.formula import FormulaError

    with pytest.raises(FormulaError):
        compute_ranking(fixture.config, use_cache=False)


def test_ranking_page_for_other_members_respects_visibility() -> None:
    """A formula ranking is an ordinary ranking: hidden ones answer 403 to others."""
    fixture = _formula_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    RankingConfig.objects.filter(pk=fixture.config.pk).update(hidden_by_staff=True)
    other = UserFactory.create()
    url = reverse("rankings:detail", args=[fixture.config.slug])
    assert _login(other).get(url).status_code == 403
    assert _login(fixture.config.owner).get(url).status_code == 200
