"""Tests for blending the previous season into a ranking (docs/prior-season-blend.md)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import MissingPolicy, PriorMode, RankingConfig
from rankings.services.as_of import (
    as_of_cache_key,
    build_as_of_matrix,
    compute_ranking_as_of,
    cutoff_for_week,
)
from rankings.services.compute import (
    build_matrix,
    cache_key,
    compute_ranking,
    prior_data_version,
)
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.prior_blend import (
    MEAN_KEYS,
    PriorSetting,
    blend_inputs,
    blend_team,
    canonical_prior,
    curve_for,
    prior_weight,
    weight_curve,
)
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Classification, StatDefinition, TeamSeason, TeamSeasonStat
from stats.services.game_totals import OPP_WIN_PCT_KEY
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    SyncRunFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON = 2031
PRIOR = SEASON - 1
YARDS = "team.total_yards"
PER_GAME = "team.total_yards_per_game"
GAMES = "team.games"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


# --- pure blend math ---------------------------------------------------------


def test_prior_weight_by_mode() -> None:
    """Off is 0, full is 1, fixed is the weight and decaying falls to 0 linearly."""
    assert prior_weight(PriorSetting(PriorMode.OFF, 0.5, 4), 0) == 0
    assert prior_weight(PriorSetting(PriorMode.FULL, 1.0, 4), 9) == 1
    assert prior_weight(PriorSetting(PriorMode.FIXED, 0.3, 4), 9) == 0.3
    decaying = PriorSetting(PriorMode.DECAYING, 0.8, 4)
    assert [prior_weight(decaying, n) for n in (0, 1, 2, 4, 9)] == pytest.approx(
        [0.8, 0.6, 0.4, 0.0, 0.0]
    )


def test_weight_curve_lists_each_game() -> None:
    """The curve has one point per game from 0 to the maximum."""
    curve = weight_curve(PriorSetting(PriorMode.DECAYING, 1.0, 2), 2)
    assert curve == [(0, 1.0), (1, 0.5), (2, 0.0)]


def test_blend_team_sums_totals_and_means_the_rest() -> None:
    """Totals add ``w * prior``; non-total stats are a weighted mean."""
    blended = blend_team(
        {YARDS: 1000.0, OPP_WIN_PCT_KEY: 0.6},
        {YARDS: 3600.0, OPP_WIN_PCT_KEY: 0.4},
        0.5,
        [YARDS, OPP_WIN_PCT_KEY],
    )
    assert blended[YARDS] == pytest.approx(2800.0)
    assert blended[OPP_WIN_PCT_KEY] == pytest.approx((0.6 + 0.5 * 0.4) / 1.5)
    assert OPP_WIN_PCT_KEY in MEAN_KEYS


def test_blend_team_without_prior_values_leaves_keys_missing() -> None:
    """A key the team has no prior value for is dropped so the policy applies."""
    assert blend_team({YARDS: 5.0}, {}, 0.5, [YARDS]) == {}
    assert blend_team({YARDS: 5.0}, None, 0.5, [YARDS]) == {}


def test_blend_team_with_no_weight_is_the_current_season() -> None:
    """A zero weight returns the current values and needs no prior data."""
    assert blend_team({YARDS: 5.0}, None, 0.0, [YARDS]) == {YARDS: 5.0}


def test_blend_team_without_current_values_takes_the_weighted_prior() -> None:
    """Before any game is played the blend is the prior season, scaled."""
    assert blend_team({}, {YARDS: 100.0}, 0.5, [YARDS]) == {YARDS: 50.0}


def test_blend_inputs_uses_each_teams_games_when_decaying() -> None:
    """A team that has played more games gets less of last season."""
    setting = PriorSetting(PriorMode.DECAYING, 1.0, 4)
    current = {1: {YARDS: 100.0}, 2: {YARDS: 100.0}}
    prior = {1: {YARDS: 400.0}, 2: {YARDS: 400.0}, 3: {YARDS: 400.0}}
    blended = blend_inputs(current, prior, setting, {1: 0.0, 2: 2.0}, [YARDS])
    assert blended[1][YARDS] == pytest.approx(500.0)
    assert blended[2][YARDS] == pytest.approx(100.0 + 0.5 * 400.0)
    assert blended[3][YARDS] == pytest.approx(400.0)  # no games yet: all prior


def test_canonical_prior_ignores_values_the_mode_does_not_read() -> None:
    """Full always weighs 1 and only decaying reads the game count."""
    off = RankingConfig(prior_mode=PriorMode.OFF, prior_weight=Decimal("0.3"))
    assert canonical_prior(off) is None
    full = RankingConfig(prior_mode=PriorMode.FULL, prior_weight=Decimal("0.3"))
    assert canonical_prior(full) == {"mode": "full", "weight": "1", "decay_games": 0}
    fixed = RankingConfig(
        prior_mode=PriorMode.FIXED, prior_weight=Decimal("0.30"), prior_decay_games=9
    )
    assert canonical_prior(fixed) == {
        "mode": "fixed",
        "weight": "0.3",
        "decay_games": 0,
    }


def test_curve_for_each_mode() -> None:
    """Off has no curve, a constant weight has two points, a fade has one per game."""
    assert curve_for(RankingConfig()) == ()
    assert curve_for(RankingConfig(prior_mode=PriorMode.FULL)) == ((0, 1.0), (12, 1.0))
    fade = curve_for(
        RankingConfig(
            prior_mode=PriorMode.DECAYING,
            prior_weight=Decimal("1.00"),
            prior_decay_games=3,
        )
    )
    assert [games for games, _ in fade] == [0, 1, 2, 3]
    assert fade[-1][1] == 0


# --- season-to-date ---------------------------------------------------------


class World:
    """Three teams with stored season stats in this season and the one before."""

    def __init__(self, **config_fields: object) -> None:
        """Create both seasons, the config and one team season per team and season."""
        self.season = SeasonFactory.create(year=SEASON)
        self.prior = SeasonFactory.create(year=PRIOR)
        self.config = RankingConfigFactory.create(season=self.season, **config_fields)
        self.yards = StatDefinitionFactory.create(key=YARDS, label="Yards")
        self.games = StatDefinitionFactory.create(key=GAMES, label="Games")
        self.per_game = StatDefinitionFactory.create(key=PER_GAME, label="Yards/game")
        RankingComponentFactory.create(
            config=self.config, stat=self.per_game, weight=Decimal(1)
        )
        self.teams: dict[str, TeamSeason] = {}
        self.prior_teams: dict[str, TeamSeason] = {}

    def team(
        self,
        name: str,
        current: tuple[float, float] | None,
        prior: tuple[float, float] | None,
        *,
        prior_class: str = Classification.FBS,
    ) -> int:
        """Add a team with ``(yards, games)`` for each season; return its team id."""
        team = TeamFactory.create(school=name)
        for season, values, store in (
            (self.season, current, self.teams),
            (self.prior, prior, self.prior_teams),
        ):
            if values is None:
                continue
            team_season = TeamSeasonFactory.create(
                season=season,
                team=team,
                classification=prior_class
                if season == self.prior
                else Classification.FBS,
            )
            store[name] = team_season
            TeamSeasonStatFactory.create(
                team_season=team_season, stat_definition=self.yards, value=values[0]
            )
            TeamSeasonStatFactory.create(
                team_season=team_season, stat_definition=self.games, value=values[1]
            )
        return team.pk


def test_off_is_unchanged() -> None:
    """With no prior option the matrix holds the current season only."""
    world = World()
    alpha = world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    assert build_matrix(world.config, SEASON, [PER_GAME])[alpha][PER_GAME] == 500.0


def test_rates_come_from_blended_totals_not_averaged_ratios() -> None:
    """Weighted totals give 350, where averaging 500 and 300 would give 400."""
    world = World(prior_mode=PriorMode.FIXED, prior_weight=Decimal("0.50"))
    alpha = world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    value = build_matrix(world.config, SEASON, [PER_GAME])[alpha][PER_GAME]
    assert value == pytest.approx((1000 + 0.5 * 3600) / (2 + 0.5 * 12))
    assert value == pytest.approx(350.0)


def test_full_prior_counts_both_seasons_equally() -> None:
    """With weight 1 the totals simply add up."""
    world = World(prior_mode=PriorMode.FULL)
    alpha = world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    value = build_matrix(world.config, SEASON, [PER_GAME])[alpha][PER_GAME]
    assert value == pytest.approx(4600 / 14)


def test_a_team_with_no_prior_data_is_missing_not_current_only() -> None:
    """A new FBS team has no last season, so the missing-value policy decides."""
    world = World(prior_mode=PriorMode.FIXED, missing_policy=MissingPolicy.EXCLUDE)
    world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    newcomer = world.team("Newcomer", (900.0, 2.0), None)
    assert newcomer not in build_matrix(world.config, SEASON, [PER_GAME])


def test_a_missing_prior_stat_is_imputed_by_the_policy() -> None:
    """With the average policy a stat missing from last season is filled in."""
    world = World(prior_mode=PriorMode.FIXED, missing_policy=MissingPolicy.AVERAGE)
    second = StatDefinitionFactory.create(key="team.sacks", label="Sacks")
    RankingComponentFactory.create(config=world.config, stat=second, weight=Decimal(1))
    alpha = world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    bravo = world.team("Bravo", (800.0, 2.0), (3000.0, 12.0))
    for name in ("Alpha", "Bravo"):
        for season_teams, value in ((world.teams, 5.0), (world.prior_teams, 30.0)):
            TeamSeasonStatFactory.create(
                team_season=season_teams[name], stat_definition=second, value=value
            )
    # Alpha has no prior sacks row: only that stat is missing.
    TeamSeasonStat.objects.filter(
        team_season=world.prior_teams["Alpha"], stat_definition=second
    ).delete()
    result = compute_ranking(world.config, use_cache=False).result
    by_team = {score.team_id: score for score in result.scores}
    assert set(by_team) == {alpha, bravo}
    assert by_team[alpha].imputed


def test_prior_season_is_read_for_teams_whatever_their_old_classification() -> None:
    """A team that was FCS last year still brings its prior stats into the FBS cohort."""
    world = World(prior_mode=PriorMode.FIXED, prior_weight=Decimal("0.50"))
    riser = world.team(
        "Riser", (1000.0, 2.0), (3600.0, 12.0), prior_class=Classification.FCS
    )
    value = build_matrix(world.config, SEASON, [PER_GAME])[riser][PER_GAME]
    assert value == pytest.approx(350.0)


def test_a_team_that_left_the_cohort_is_not_ranked() -> None:
    """A team with prior stats but no current-season team season is left out."""
    world = World(prior_mode=PriorMode.FIXED)
    world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    gone = world.team("Gone", None, (3600.0, 12.0))
    assert gone not in build_matrix(world.config, SEASON, [PER_GAME])


def test_prior_season_without_stats_leaves_the_cohort_unranked() -> None:
    """If last season was never synced the blend has nothing to add, so nobody scores."""
    world = World(prior_mode=PriorMode.FIXED)
    world.team("Alpha", (1000.0, 2.0), None)
    assert build_matrix(world.config, SEASON, [PER_GAME]) == {}


def test_decaying_uses_games_played_this_season() -> None:
    """A team with all its decay games played is back to the current season only."""
    world = World(
        prior_mode=PriorMode.DECAYING,
        prior_weight=Decimal("1.00"),
        prior_decay_games=2,
    )
    fresh = world.team("Fresh", (0.0, 0.0), (3600.0, 12.0))
    seasoned = world.team("Seasoned", (900.0, 2.0), (3600.0, 12.0))
    for name in ("Fresh", "Seasoned"):
        opponent = TeamSeasonFactory.create(season=world.season)
        for _ in range(2 if name == "Seasoned" else 0):
            GameFactory.create(
                season=world.season,
                start_date=datetime(2026, 8, 1, tzinfo=UTC),
                home_team_season=world.teams[name],
                away_team_season=opponent,
                completed=True,
                home_points=10,
                away_points=7,
            )
    matrix = build_matrix(world.config, SEASON, [PER_GAME])
    assert matrix[fresh][PER_GAME] == pytest.approx(300.0)
    assert matrix[seasoned][PER_GAME] == pytest.approx(450.0)


def test_cache_does_not_mix_prior_settings_or_prior_data() -> None:
    """The key changes with the recipe and with a new sync of last season."""
    world = World()
    world.team("Alpha", (1000.0, 2.0), (3600.0, 12.0))
    plain = compute_ranking(world.config)
    assert not plain.from_cache
    world.config.prior_mode = PriorMode.FULL
    world.config.save()
    blended = compute_ranking(world.config)
    assert not blended.from_cache
    assert compute_ranking(world.config).from_cache
    assert prior_data_version(world.config, SEASON) == 0
    SyncRunFactory.create(season=PRIOR)
    assert prior_data_version(world.config, SEASON) != 0
    assert not compute_ranking(world.config).from_cache


def test_prior_run_id_only_changes_blended_keys() -> None:
    """A ranking without the option keeps the key it always had."""
    assert cache_key("h", SEASON, 3) == f"ranking:v1:h:{SEASON}:3"
    assert cache_key("h", SEASON, 3, 7).endswith(":prior7")
    cutoff = datetime(2031, 9, 1, tzinfo=UTC)
    assert as_of_cache_key("h", SEASON, cutoff, 3).count(":") == as_of_cache_key(
        "h", SEASON, cutoff, 3, None
    ).count(":")
    assert as_of_cache_key("h", SEASON, cutoff, 3, 7).endswith(":prior7")
    assert prior_data_version(RankingConfig(), SEASON) is None


# --- hash --------------------------------------------------------------------


def test_hash_ignores_off_and_unread_values() -> None:
    """Off keeps the old hash; weight is ignored for full and games unless decaying."""
    world = World()
    base = compute_config_hash(world.config)
    world.config.prior_weight = Decimal("0.10")
    world.config.prior_decay_games = 3
    assert compute_config_hash(world.config) == base
    world.config.prior_mode = PriorMode.FULL
    full = compute_config_hash(world.config)
    assert full != base
    world.config.prior_weight = Decimal("0.90")
    assert compute_config_hash(world.config) == full


def test_hash_changes_with_the_inputs_each_mode_reads() -> None:
    """Fixed reads the weight; decaying reads the weight and the games."""
    world = World(prior_mode=PriorMode.FIXED, prior_weight=Decimal("0.30"))
    fixed = compute_config_hash(world.config)
    world.config.prior_weight = Decimal("0.40")
    assert compute_config_hash(world.config) != fixed
    world.config.prior_mode = PriorMode.DECAYING
    decaying = compute_config_hash(world.config)
    world.config.prior_decay_games = 9
    assert compute_config_hash(world.config) != decaying


def test_fork_copies_the_setting() -> None:
    """A fork keeps the prior option and so the hash."""
    world = World(prior_mode=PriorMode.DECAYING, prior_weight=Decimal("0.70"))
    world.config.refresh_from_db()  # the component signal updated the hash in the database
    fork = fork_ranking(UserFactory.create(), world.config)
    assert (fork.prior_mode, fork.prior_weight) == (PriorMode.DECAYING, Decimal("0.70"))
    assert fork.config_hash == world.config.config_hash


# --- as of a past week -------------------------------------------------------


class AsOfWorld:
    """Two teams with box scores last season and in weeks 1 and 2 of this one."""

    def __init__(self, **config_fields: object) -> None:
        """Create the seasons, the config and last season's games."""
        self.season = SeasonFactory.create(year=SEASON)
        self.prior = SeasonFactory.create(year=PRIOR)
        self.config = RankingConfigFactory.create(season=self.season, **config_fields)
        self.yards = StatDefinitionFactory.create(key=YARDS, label="Yards")
        self.per_game = StatDefinitionFactory.create(key=PER_GAME, label="Yards/game")
        RankingComponentFactory.create(
            config=self.config, stat=self.per_game, weight=Decimal(1)
        )
        self.ids: dict[str, int] = {}
        self.seasons: dict[tuple[str, int], TeamSeason] = {}
        for name in ("Alpha", "Bravo"):
            team = TeamFactory.create(school=name)
            self.ids[name] = team.pk
            for year, season in ((SEASON, self.season), (PRIOR, self.prior)):
                self.seasons[name, year] = TeamSeasonFactory.create(
                    season=season, team=team
                )

    def play(
        self, year: int, when: datetime, name: str, yards: float, week: int = 1
    ) -> None:
        """Play one game for ``name`` in ``year`` with a total-yards box score."""
        game = GameFactory.create(
            season_id=year,
            week=week,
            start_date=when,
            home_team_season=self.seasons[name, year],
            away_team_season=TeamSeasonFactory.create(season_id=year),
        )
        TeamGameStatFactory.create(
            game=game,
            team_season=self.seasons[name, year],
            stat_definition=self.yards,
            value=yards,
        )


def _kick(week: int) -> datetime:
    """Return a kickoff in this season, one week apart from Aug 30."""
    return datetime(2031, 8, 30, 19, 30, tzinfo=UTC) + timedelta(weeks=week - 1)


def test_as_of_first_week_ranks_from_last_season() -> None:
    """With no games yet, a blended ranking still orders teams by last season."""
    world = AsOfWorld(prior_mode=PriorMode.FULL)
    for game_number in range(2):
        world.play(PRIOR, datetime(2030, 9, 1 + game_number, tzinfo=UTC), "Alpha", 500)
        world.play(PRIOR, datetime(2030, 9, 1 + game_number, tzinfo=UTC), "Bravo", 300)
    world.play(SEASON, _kick(1), "Alpha", 1)  # the week-1 game itself
    cutoff = cutoff_for_week(SEASON, "regular", 1)
    assert cutoff is not None
    matrix, _games = build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)
    assert matrix[world.ids["Alpha"]][PER_GAME] == pytest.approx(500.0)
    assert matrix[world.ids["Bravo"]][PER_GAME] == pytest.approx(300.0)
    ranked = compute_ranking_as_of(world.config, cutoff, use_cache=False).result
    assert ranked is not None
    assert [s.team_id for s in ranked.scores] == [
        world.ids["Alpha"],
        world.ids["Bravo"],
    ]


def test_as_of_without_the_option_has_nothing_in_week_one() -> None:
    """Existing rankings are unchanged: week 1 still has no data."""
    world = AsOfWorld()
    world.play(PRIOR, datetime(2030, 9, 1, tzinfo=UTC), "Alpha", 500)
    world.play(SEASON, _kick(1), "Alpha", 1)
    cutoff = cutoff_for_week(SEASON, "regular", 1)
    assert cutoff is not None
    assert build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)[0] == {}


def test_as_of_decay_follows_games_before_the_cutoff() -> None:
    """After one of two decay games, half the prior weight remains."""
    world = AsOfWorld(
        prior_mode=PriorMode.DECAYING,
        prior_weight=Decimal("1.00"),
        prior_decay_games=2,
    )
    world.play(PRIOR, datetime(2030, 9, 1, tzinfo=UTC), "Alpha", 400)
    world.play(PRIOR, datetime(2030, 9, 8, tzinfo=UTC), "Alpha", 400)
    world.play(SEASON, _kick(1), "Alpha", 100)
    world.play(SEASON, _kick(2), "Alpha", 9999, week=2)
    cutoff = cutoff_for_week(SEASON, "regular", 2)
    assert cutoff is not None
    matrix, _games = build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)
    # Totals: 100 + 0.5 * 800 over 1 + 0.5 * 2 games.
    assert matrix[world.ids["Alpha"]][PER_GAME] == pytest.approx(250.0)


def test_no_lookahead_with_a_prior_season() -> None:
    """Games at or after the cutoff change nothing; only earlier seasons feed the blend."""
    world = AsOfWorld(prior_mode=PriorMode.FIXED, prior_weight=Decimal("0.50"))
    world.play(PRIOR, datetime(2030, 9, 1, tzinfo=UTC), "Alpha", 400)
    world.play(SEASON, _kick(1), "Alpha", 100)
    world.play(SEASON, _kick(2), "Bravo", 1, week=2)  # makes week 2 start here
    cutoff = cutoff_for_week(SEASON, "regular", 2)
    assert cutoff is not None
    before, count = build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)
    world.play(SEASON, cutoff, "Alpha", 9999, week=2)  # kicks off at the cutoff
    world.play(SEASON, _kick(5), "Alpha", 9999, week=5)
    after, after_count = build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)
    assert after == before
    assert after_count == count
    assert before[world.ids["Alpha"]][PER_GAME] == pytest.approx(
        (100 + 0.5 * 400) / (1 + 0.5)
    )


def test_as_of_cache_is_per_setting() -> None:
    """Changing the option never serves another setting's cached result."""
    world = AsOfWorld()
    world.play(PRIOR, datetime(2030, 9, 1, tzinfo=UTC), "Alpha", 400)
    world.play(PRIOR, datetime(2030, 9, 1, tzinfo=UTC), "Bravo", 200)
    cutoff = _kick(1)
    plain = compute_ranking_as_of(world.config, cutoff)
    assert plain.result is None or not plain.result.scores
    world.config.prior_mode = PriorMode.FULL
    world.config.save()
    blended = compute_ranking_as_of(world.config, cutoff)
    assert not blended.from_cache
    assert blended.result is not None
    assert len(blended.result.scores) == 2


# --- forms and views ---------------------------------------------------------


def _options(**extra: str) -> dict[str, str]:
    """Return a valid set of posted builder options."""
    return {
        "title": "Prior",
        "season": str(SEASON),
        "cohort": "fbs",
        "conference": "",
        "normalization": "zscore",
        "missing_policy": "exclude",
        "visibility": "link_only",
    } | extra


def test_form_without_prior_fields_keeps_the_defaults() -> None:
    """An older post that omits the fields still saves, with the option off."""
    SeasonFactory.create(year=SEASON)
    form = RankingBuilderForm(_options())
    assert form.is_valid(), form.errors
    assert form.instance.prior_mode == PriorMode.OFF


@pytest.mark.parametrize("weight", ["0", "1.5", "-0.2"])
def test_form_rejects_a_weight_outside_range_when_it_is_read(weight: str) -> None:
    """Fixed and decaying need a weight from 0.01 to 1."""
    SeasonFactory.create(year=SEASON)
    for mode in ("fixed", "decaying"):
        form = RankingBuilderForm(
            _options(prior_mode=mode, prior_weight=weight, prior_decay_games="4")
        )
        assert not form.is_valid()
        assert "prior_weight" in form.errors


def test_form_ignores_the_weight_when_full() -> None:
    """Full does not read the weight, so a value sent for it is dropped (#571)."""
    SeasonFactory.create(year=SEASON)
    form = RankingBuilderForm(_options(prior_mode="full", prior_weight="0"))
    assert form.is_valid(), form.errors
    assert RankingBuilderForm(_options(prior_mode="full")).is_valid()


@pytest.mark.parametrize("mode", ["off", "full"])
def test_hidden_options_are_neither_validated_nor_saved(mode: str) -> None:
    """A weight or fade-out sent with a mode that ignores it never fails or sticks."""
    SeasonFactory.create(year=SEASON)
    form = RankingBuilderForm(
        _options(prior_mode=mode, prior_weight="nonsense", prior_decay_games="x")
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data["prior_weight"] == Decimal("0.50")
    assert form.cleaned_data["prior_decay_games"] == 6


def test_fade_out_is_only_read_by_the_decaying_mode() -> None:
    """Fixed reads the weight but not the fade-out; decaying reads both."""
    SeasonFactory.create(year=SEASON)
    fixed = RankingBuilderForm(
        _options(prior_mode="fixed", prior_weight="0.3", prior_decay_games="x")
    )
    assert fixed.is_valid(), fixed.errors
    assert fixed.cleaned_data["prior_weight"] == Decimal("0.3")
    decaying = RankingBuilderForm(
        _options(prior_mode="decaying", prior_weight="0.3", prior_decay_games="x")
    )
    assert not decaying.is_valid()
    assert "prior_decay_games" in decaying.errors


def test_builder_marks_the_options_for_the_script(client: Client) -> None:
    """The page tags the weight and fade-out with the modes that read them."""
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    SeasonFactory.create(year=SEASON)
    html = client.get(reverse("rankings:new")).content.decode()
    assert 'data-prior-modes="fixed decaying"' in html
    assert 'data-prior-modes="decaying"' in html
    assert "data-prior-mode" in html


def _login(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # factory user
    return client


def test_owner_saves_the_option_and_the_preview_shows_the_curve() -> None:
    """Posting the builder form stores the setting; the preview panel plots the weights."""
    world = World()
    owner = world.config.owner
    assert owner is not None
    client = _login(owner)
    url = reverse("rankings:edit", args=[world.config.slug])
    stat = world.per_game.key
    response = client.post(
        url,
        _options(prior_mode="decaying", prior_weight="0.80", prior_decay_games="4")
        | {"stat": stat, "weight": "1"},
    )
    assert response.status_code == 302
    world.config.refresh_from_db()
    assert world.config.prior_mode == PriorMode.DECAYING
    assert world.config.prior_decay_games == 4
    page = client.get(url).content.decode()
    assert "Prior year" in page
    assert "<progress" in page
    assert "style=" not in page.split("<progress", 1)[1].split("</progress>", 1)[0]


def test_only_the_owner_may_change_the_setting() -> None:
    """Other members, staff and anonymous visitors cannot edit the option."""
    world = World()
    url = reverse("rankings:edit", args=[world.config.slug])
    body = _options(prior_mode="full") | {"stat": world.per_game.key, "weight": "1"}
    for user in (UserFactory.create(), UserFactory.create(staff=True)):
        assert _login(user).post(url, body).status_code == 403
    assert Client().post(url, body).status_code == 302
    world.config.refresh_from_db()
    assert world.config.prior_mode == PriorMode.OFF


def test_stat_definition_fixture_is_used() -> None:
    """The world helper registers the stats the components read."""
    World()
    assert StatDefinition.objects.filter(key=PER_GAME).exists()
