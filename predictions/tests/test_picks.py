"""Tests for team score snapshots, margin parameters and pick generation."""

from datetime import timedelta
from decimal import Decimal
from math import sqrt

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from predictions.models import (
    NoPickReason,
    Pick,
    PickStatus,
    PredictiveModel,
    TeamScoreSnapshot,
)
from predictions.services.classify import hash_snapshot, snapshot_config
from predictions.services.margin import DEFAULT_SIGMA, win_probability
from predictions.services.parameters import parameters_for
from predictions.services.picks import generate_picks, ranks_in_force
from predictions.services.team_scores import score_teams_as_of
from predictions.tests.factories import PickFactory, PredictiveModelFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Game, PollType, SeasonType
from stats.tests.factories import (
    BettingLineFactory,
    GameFactory,
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    SyncRunFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
# Alpha's composite is sqrt(1.5): both stats put it first of three (z = 1.2247).
ALPHA_Z = sqrt(1.5)
NOW = week_start(2) - timedelta(days=1)


def _world() -> tuple[Fixture, PredictiveModel]:
    """Play week 1 for three teams and make a model from their ranking."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), WEEK_1)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    return fixture, model


def _upcoming(fixture: Fixture, home: str, away: str, **fields: object) -> Game:
    """Schedule a week 2 game between two of the fixture's teams."""
    return GameFactory.create(
        season_id=SEASON,
        week=2,
        start_date=week_start(2),
        home_team_season=fixture.teams[home],
        away_team_season=fixture.teams[away],
        **fields,
    )


def _pick(model: PredictiveModel, game: Game) -> Pick:
    """Return the model's pick for ``game``."""
    return Pick.objects.get(model=model, game=game)


def test_pick_uses_scores_from_games_before_now() -> None:
    """Margin, probability and side follow ADR 0006 from the stored scores."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    summary = generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert summary.picks >= 1
    assert pick.status == PickStatus.PICK
    assert pick.home_snapshot.score == pytest.approx(ALPHA_Z)
    assert pick.away_snapshot.score == pytest.approx(0.0)
    assert pick.margin == pytest.approx(10.0 * ALPHA_Z + 2.5)
    assert pick.pick_home is True
    assert pick.home_win_probability == pytest.approx(
        win_probability(10.0 * ALPHA_Z + 2.5, DEFAULT_SIGMA)
    )
    assert pick.hfa_applied == 2.5
    assert (pick.k, pick.sigma, pick.params_fitted) == (10.0, DEFAULT_SIGMA, False)


def test_neutral_site_has_no_home_advantage() -> None:
    """A neutral-site game applies zero HFA."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo", neutral_site=True)
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert pick.hfa_applied == 0.0
    assert pick.margin == pytest.approx(10.0 * ALPHA_Z)


def test_underdog_home_team_flips_the_pick() -> None:
    """When the away team is much better the pick is the away side."""
    fixture, model = _world()
    game = _upcoming(fixture, "Charlie", "Alpha")
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert pick.pick_home is False
    assert pick.home_win_probability is not None
    assert pick.home_win_probability < 0.5


def test_team_without_data_gets_a_no_pick_with_a_reason() -> None:
    """An unscored team never gets a guessed pick."""
    fixture, model = _world()
    stranger = TeamSeasonFactory.create(
        season_id=SEASON, team=TeamFactory.create(school="Stranger")
    )
    home_game = GameFactory.create(
        season_id=SEASON,
        week=2,
        start_date=week_start(2),
        home_team_season=stranger,
        away_team_season=fixture.teams["Alpha"],
    )
    away_game = GameFactory.create(
        season_id=SEASON,
        week=2,
        start_date=week_start(2),
        home_team_season=fixture.teams["Alpha"],
        away_team_season=stranger,
    )
    both = GameFactory.create(
        season_id=SEASON,
        week=2,
        start_date=week_start(2),
        home_team_season=stranger,
        away_team_season=TeamSeasonFactory.create(season_id=SEASON),
    )
    generate_picks(model, now=NOW)
    for game, reason in (
        (home_game, NoPickReason.HOME_UNSCORED),
        (away_game, NoPickReason.AWAY_UNSCORED),
        (both, NoPickReason.BOTH_UNSCORED),
    ):
        pick = _pick(model, game)
        assert pick.status == PickStatus.NO_PICK
        assert pick.no_pick_reason == reason
        assert pick.margin is None
        assert pick.pick_home is None
        assert pick.home_win_probability is None
    stranger_snapshot = TeamScoreSnapshot.objects.get(
        model=model, game=home_game, team_season=stranger
    )
    assert stranger_snapshot.score is None


def test_week_one_has_no_data_so_every_game_is_a_no_pick() -> None:
    """Before any game is played nothing can be scored."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    game = _upcoming(fixture, "Alpha", "Bravo")
    generate_picks(model, now=week_start(1))
    assert _pick(model, game).status == PickStatus.NO_PICK


def test_no_lookahead_later_games_do_not_change_scores() -> None:
    """Games at or after the cutoff never reach a score or a pick."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    before = score_teams_as_of(model, SEASON, NOW)
    # A huge Bravo game on the day of the target game, and one far later.
    add_game(fixture, 2, week_start(2), {"Bravo": (9000.0, 0.0)})
    add_game(fixture, 3, week_start(3), {"Charlie": (9000.0, 0.0)})
    after = score_teams_as_of(model, SEASON, NOW)
    assert {k: v.composite for k, v in before.scores.items()} == {
        k: v.composite for k, v in after.scores.items()
    }
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert pick.home_snapshot.score == pytest.approx(ALPHA_Z)
    assert pick.away_snapshot.score == pytest.approx(0.0)
    assert pick.home_snapshot.cutoff == NOW


def test_snapshot_records_components_and_data_version() -> None:
    """A snapshot stores contributions and the newest non-status sync run."""
    fixture, model = _world()
    SyncRunFactory.create(season=SEASON)
    latest = SyncRunFactory.create(season=SEASON)
    SyncRunFactory.create(season=SEASON, kind="status")
    game = _upcoming(fixture, "Alpha", "Bravo")
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    snapshot = pick.home_snapshot
    assert snapshot.sync_run_id == latest.pk
    assert pick.sync_run_id == latest.pk
    assert set(snapshot.components["contributions"]) == set(GAME_LEVEL_KEYS)
    assert snapshot.components["unavailable"] == []


def test_line_is_the_consensus_known_at_the_time() -> None:
    """The stored line ignores rows fetched after ``now``."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    BettingLineFactory.create(
        game=game, provider="consensus", spread=Decimal("-7.0"), fetched_at=NOW
    )
    BettingLineFactory.create(
        game=game,
        provider="consensus",
        spread=Decimal("3.0"),
        fetched_at=NOW + timedelta(hours=1),
    )
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert pick.line_spread == Decimal("-7.00")
    assert pick.line_favorite == "home"
    assert pick.line_provider == "consensus"
    assert pick.line_fetched_at == NOW


def test_line_from_median_of_providers_and_missing_line() -> None:
    """Several providers are medianed; no line leaves the fields blank."""
    fixture, model = _world()
    with_lines = _upcoming(fixture, "Alpha", "Bravo")
    without = _upcoming(fixture, "Bravo", "Charlie")
    for provider, spread in (("A", "-3"), ("B", "-5"), ("C", "-9")):
        BettingLineFactory.create(
            game=with_lines,
            provider=provider,
            spread=Decimal(spread),
            fetched_at=NOW - timedelta(hours=1),
        )
    generate_picks(model, now=NOW)
    pick = _pick(model, with_lines)
    assert pick.line_provider == "median:3"
    assert pick.line_spread == Decimal("-5.00")
    blank = _pick(model, without)
    assert blank.line_spread is None
    assert blank.line_favorite == ""
    assert blank.line_provider == ""


def test_ranks_in_force_use_polls_known_by_now() -> None:
    """AP and CFP ranks come from the newest poll seen by ``now``."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    old = PollFactory.create(
        season_id=SEASON, week=1, first_seen_at=NOW - timedelta(days=5)
    )
    PollEntryFactory.create(poll=old, team_season=fixture.teams["Alpha"], rank=9)
    newer = PollFactory.create(
        season_id=SEASON, week=2, first_seen_at=NOW - timedelta(hours=1)
    )
    PollEntryFactory.create(poll=newer, team_season=fixture.teams["Alpha"], rank=3)
    PollEntryFactory.create(poll=newer, team_season=fixture.teams["Bravo"], rank=12)
    future = PollFactory.create(
        season_id=SEASON, week=3, first_seen_at=NOW + timedelta(days=1)
    )
    PollEntryFactory.create(poll=future, team_season=fixture.teams["Alpha"], rank=1)
    cfp = PollFactory.create(
        season_id=SEASON,
        week=1,
        poll_type=PollType.CFP,
        season_type=SeasonType.POSTSEASON,
        first_seen_at=NOW - timedelta(hours=2),
    )
    PollEntryFactory.create(poll=cfp, team_season=fixture.teams["Bravo"], rank=4)
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert (pick.home_ap_rank, pick.away_ap_rank) == (3, 12)
    assert pick.ap_poll == newer
    assert (pick.home_cfp_rank, pick.away_cfp_rank) == (None, 4)
    assert pick.cfp_poll == cfp
    assert ranks_in_force(game, PollType.AP, NOW - timedelta(days=10)).poll is None


def test_generation_is_idempotent_and_skips_untracked_games() -> None:
    """Re-running adds nothing; finished, cancelled and pre-creation games are skipped."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    done = _upcoming(fixture, "Bravo", "Charlie", completed=True)
    cancelled = _upcoming(fixture, "Charlie", "Alpha", completed=True, cancelled=True)
    first = generate_picks(model, now=NOW)
    again = generate_picks(model, now=NOW)
    assert first.picks >= 1
    assert (again.picks, again.no_picks) == (0, 0)
    assert Pick.objects.filter(model=model, game=game).count() == 1
    assert not Pick.objects.filter(game__in=(done, cancelled)).exists()
    # A model made after kickoff never back-fills that game.
    late = PredictiveModelFactory.create(
        config_snapshot=model.config_snapshot, config_hash=model.config_hash
    )
    PredictiveModel.objects.filter(pk=late.pk).update(
        created_at=week_start(2) + timedelta(hours=1)
    )
    late.refresh_from_db()
    generate_picks(late, now=NOW)
    assert not Pick.objects.filter(model=late, game=game).exists()


def test_retired_model_makes_no_picks() -> None:
    """A retired model tracks nothing new."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    model.retired_at = timezone.now()
    model.save()
    generate_picks(model, now=NOW)
    assert not Pick.objects.filter(game=game).exists()


def test_before_limits_how_far_ahead_picks_are_made() -> None:
    """Games after ``before`` are left for a later run."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    generate_picks(model, now=NOW, before=week_start(2) - timedelta(hours=1))
    assert not Pick.objects.filter(game=game).exists()
    generate_picks(model, now=NOW, before=week_start(2))
    assert Pick.objects.filter(game=game).exists()


def test_defaults_are_stored_once_when_history_is_short() -> None:
    """With under 200 earlier games the defaults are stored and never refitted."""
    _fixture, model = _world()
    params = parameters_for(model, SEASON)
    assert (params.k, params.sigma, params.fitted) == (10.0, DEFAULT_SIGMA, False)
    model.refresh_from_db()
    assert (model.k, model.sigma, model.params_fitted) == (10.0, DEFAULT_SIGMA, False)
    PredictiveModel.objects.filter(pk=model.pk).update(k=4.0, sigma=9.0)
    model.refresh_from_db()
    assert parameters_for(model, SEASON).k == 4.0


def _prior_season(fixture: Fixture, season: int, margins: dict[str, int]) -> None:
    """Play a week 1 of box scores and a week 2 game for each away team in ``season``."""
    SeasonFactory.create(year=season)
    teams = {
        name: TeamSeasonFactory.create(season_id=season, team=team_season.team)
        for name, team_season in fixture.teams.items()
    }
    shifted = Fixture(fixture.config, teams, fixture.points, fixture.allowed)
    # Reuse add_game's shape for a different season.
    for name, (first, second) in WEEK_1.items():
        game = GameFactory.create(
            season_id=season,
            week=1,
            start_date=week_start(1).replace(year=season),
            home_team_season=teams[name],
        )
        for stat, value in ((shifted.points, first), (shifted.allowed, second)):
            TeamGameStatFactory.create(
                game=game, team_season=teams[name], stat_definition=stat, value=value
            )
    for home, margin in margins.items():
        away = "Bravo" if home != "Bravo" else "Charlie"
        GameFactory.create(
            season_id=season,
            week=2,
            start_date=week_start(2).replace(year=season),
            home_team_season=teams[home],
            away_team_season=teams[away],
            home_points=30 + margin,
            away_points=30,
            completed=True,
        )


def test_fit_uses_only_earlier_seasons() -> None:
    """Enough earlier games give a fitted k; the target season never changes it."""
    fixture, model = _world()
    _prior_season(fixture, SEASON - 1, {"Alpha": 20, "Charlie": -15, "Bravo": 3})
    # A finished game in the target season, with a wild result, is not in the fit.
    _upcoming(fixture, "Alpha", "Bravo", completed=True, home_points=99, away_points=0)
    params = parameters_for(model, SEASON, min_games=3)
    assert params.fitted is True
    assert params.k > 0
    model.refresh_from_db()
    assert model.params_fitted is True
    assert model.k == pytest.approx(params.k)


def test_pick_rows_must_match_their_status() -> None:
    """The database refuses a no_pick that carries a margin."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    pick.status = PickStatus.NO_PICK
    with pytest.raises(IntegrityError), transaction.atomic():
        pick.save()


def test_one_snapshot_per_model_game_and_team() -> None:
    """A second snapshot for the same model, game and team is refused."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    generate_picks(model, now=NOW)
    snapshot = _pick(model, game).home_snapshot
    with pytest.raises(IntegrityError), transaction.atomic():
        TeamScoreSnapshot.objects.create(
            model=model,
            game=game,
            team_season=snapshot.team_season,
            cutoff=NOW,
        )


def test_factories_build_a_valid_pick() -> None:
    """The pick factory satisfies the status constraint."""
    pick = PickFactory.create()
    assert pick.status == PickStatus.PICK
    assert pick.home_snapshot.model == pick.model
