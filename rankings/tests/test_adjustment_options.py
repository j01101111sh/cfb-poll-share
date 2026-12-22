"""Tests for tunable opponent adjustment: penalty, home field and new stats (#869)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache

from accounts.tests.factories import UserFactory
from predictions.services.classify import make_predictive
from predictions.services.team_scores import score_teams_as_of
from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import RankingConfig
from rankings.services.as_of import build_as_of_matrix
from rankings.services.builder_steps import GAMES, error_steps
from rankings.services.compute import compute_ranking
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.recipe_io import (
    import_recipe,
    parse_recipe_text,
    recipe_json,
)
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import StatDefinition, TeamSeason
from stats.services.opponent_adjusted import (
    Observation,
    adjusted_team_stats,
    solve,
)
from stats.services.opponent_adjusted_options import AdjustOptions
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025
FIRST = datetime(2025, 9, 6, 19, 0, tzinfo=UTC)
KEY = "team.adj_points_for"
HOME = AdjustOptions(home_field=True)


@pytest.fixture(autouse=True)
def fresh_cache() -> None:
    """Keep identical recipes in different tests from sharing results."""
    cache.clear()


def _teams() -> dict[str, TeamSeason]:
    """Create a season of three teams and the stat definitions."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    return {
        name: TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=name)
        )
        for name in ("Alpha", "Bravo", "Charlie")
    }


def _play(
    home: TeamSeason,
    away: TeamSeason,
    score: tuple[int, int],
    week: int = 0,
    **fields: object,
) -> None:
    """Play a completed game ``week`` weeks into the season."""
    GameFactory.create(
        **{
            "season_id": YEAR,
            "home_team_season": home,
            "away_team_season": away,
            "home_points": score[0],
            "away_points": score[1],
            "completed": True,
            "start_date": FIRST + timedelta(weeks=week),
            **fields,
        }
    )


def test_home_field_recovers_a_known_edge() -> None:
    """Data with a 3 point edge is solved back, and neutral games get none."""
    observations = []
    for team, opponent in ((1, 2), (2, 1), (1, 3), (3, 1), (2, 3), (3, 2)):
        for _ in range(5):
            observations.append(Observation(team, opponent, 23.0, 1))
            observations.append(Observation(opponent, team, 17.0, -1))
    solution = solve(observations, ridge=0.5, home_field=True)
    assert solution is not None
    assert solution.home == pytest.approx(3.0, abs=0.01)
    assert solution.offense[1] == pytest.approx(0.0, abs=0.01)
    neutral = [Observation(o.team, o.opponent, o.value) for o in observations]
    flat = solve(neutral, home_field=True)
    assert flat is not None
    assert flat.home == 0.0


def test_penalty_changes_how_hard_teams_shrink() -> None:
    """A heavier penalty pulls a one-game team closer to average."""
    observations = [Observation(1, 2, 40.0), Observation(2, 1, 0.0)]
    light = solve(observations, ridge=0.5)
    heavy = solve(observations, ridge=20.0)
    assert light is not None
    assert heavy is not None
    assert light.offense[1] > heavy.offense[1] > 0


def test_default_options_match_no_options() -> None:
    """Passing the defaults gives the same values as before the options existed."""
    teams = _teams()
    _play(teams["Alpha"], teams["Bravo"], (31, 14))
    _play(teams["Charlie"], teams["Alpha"], (10, 24), week=1)
    assert adjusted_team_stats(YEAR, [KEY]) == adjusted_team_stats(
        YEAR, [KEY], options=AdjustOptions()
    )
    assert adjusted_team_stats(YEAR, [KEY]) != adjusted_team_stats(
        YEAR, [KEY], options=AdjustOptions(ridge=1.0)
    )


def test_home_field_never_looks_ahead() -> None:
    """A game at or after the cutoff changes neither ratings nor the home value."""
    teams = _teams()
    _play(teams["Alpha"], teams["Bravo"], (31, 14))
    _play(teams["Charlie"], teams["Alpha"], (28, 10), week=1)
    cutoff = FIRST + timedelta(weeks=2)
    before = adjusted_team_stats(YEAR, [KEY], before=cutoff, options=HOME)
    _play(teams["Bravo"], teams["Charlie"], (70, 0), week=2)
    _play(teams["Bravo"], teams["Alpha"], (63, 3), week=3)
    assert adjusted_team_stats(YEAR, [KEY], before=cutoff, options=HOME) == before


@pytest.mark.parametrize(
    ("stat", "key", "per_play"),
    [
        ("team.turnovers_lost", "team.adj_turnovers_lost", False),
        ("team.sacks", "team.adj_sacks", False),
        ("team.first_downs", "team.adj_first_downs_for", False),
        ("team.total_yards", "team.adj_yards_per_play_for", True),
        ("team.off_successful_plays", "team.adj_success_rate_for", True),
        ("team.off_total_ppa", "team.adj_ppa_for", True),
    ],
)
def test_new_metrics_read_both_box_scores(stat: str, key: str, per_play: bool) -> None:
    """Each new stat ranks the team with more of it above the other."""
    teams = _teams()
    _play(teams["Alpha"], teams["Bravo"], (31, 14))
    game = teams["Alpha"].home_games.get()  # ty: ignore[missing-attribute]  # reverse accessor is untyped
    for name, value in (("Alpha", 40.0), ("Bravo", 20.0)):
        for stat_key, amount in ((stat, value), ("team.off_plays", 80.0)):
            if stat_key == "team.off_plays" and not per_play:
                continue
            TeamGameStatFactory.create(
                game=game,
                team_season=teams[name],
                stat_definition=StatDefinition.objects.get(key=stat_key),
                value=amount,
            )
    values = adjusted_team_stats(YEAR, [key])
    assert values[teams["Alpha"].pk][key] > values[teams["Bravo"].pk][key]


def _config(**fields: object) -> RankingConfig:
    """Create a weighted ranking over adjusted points."""
    config = RankingConfigFactory.create(season_id=YEAR, **fields)
    RankingComponentFactory.create(
        config=config, stat=StatDefinition.objects.get(key=KEY), weight=Decimal(1)
    )
    config.refresh_from_db()
    return config


def test_options_change_hash_and_results_only_when_not_default() -> None:
    """A default choice keeps the old hash; a real one never shares a cache entry."""
    teams = _teams()
    _play(teams["Alpha"], teams["Bravo"], (31, 14))
    _play(teams["Bravo"], teams["Charlie"], (17, 13), week=1)
    plain = _config()
    original = compute_config_hash(plain)
    plain.adjust_penalty = Decimal("4.00")
    assert compute_config_hash(plain) == original
    tuned = _config(adjust_penalty=Decimal(1), adjust_home_field=True)
    assert tuned.config_hash != plain.config_hash
    default_scores = compute_ranking(plain).result
    assert compute_ranking(tuned).result != default_scores
    matrix, _ = build_as_of_matrix(tuned, YEAR, [KEY], None)
    base, _ = build_as_of_matrix(plain, YEAR, [KEY], None)
    assert matrix != base


def test_fork_and_recipe_keep_options() -> None:
    """A fork and an imported recipe solve the same way as the source."""
    teams = _teams()
    _play(teams["Alpha"], teams["Bravo"], (31, 14))
    config = _config(adjust_penalty=Decimal("2.5"), adjust_home_field=True)
    other = UserFactory.create()
    assert fork_ranking(other, config).config_hash == config.config_hash
    imported = import_recipe(other, parse_recipe_text(recipe_json(config)))
    assert imported.config_hash == config.config_hash
    assert "adjust_" not in recipe_json(_config())


def test_locked_model_keeps_its_options() -> None:
    """Changing the ranking's options never changes a model made from it."""
    teams = _teams()
    _play(teams["Alpha"], teams["Bravo"], (31, 14))
    _play(teams["Bravo"], teams["Charlie"], (17, 13), week=1)
    owner = UserFactory.create()
    config = _config(owner=owner, adjust_penalty=Decimal(1))
    model = make_predictive(owner, config)
    cutoff = FIRST + timedelta(weeks=2)
    scores = score_teams_as_of(model, YEAR, cutoff).scores
    config.adjust_penalty = Decimal(15)
    config.adjust_home_field = True
    config.save()
    assert score_teams_as_of(model, YEAR, cutoff).scores == scores


@pytest.mark.parametrize("penalty", ["0", "0.4", "21", "-1", "x", "nan"])
def test_bad_penalty_is_rejected(penalty: str) -> None:
    """A penalty outside 0.5 to 20 does not validate."""
    form = RankingBuilderForm(
        {
            "title": "t",
            "cohort": "fbs",
            "normalization": "zscore",
            "missing_policy": "exclude",
            "visibility": "link_only",
            "adjust_penalty": penalty,
        },
        instance=RankingConfig(),
    )
    assert "adjust_penalty" in form.errors
    # The error opens the step that draws the field.
    assert GAMES in error_steps(form, [])
