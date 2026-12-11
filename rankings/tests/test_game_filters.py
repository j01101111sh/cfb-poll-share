"""Tests for the FBS-only and last-N game filters (docs/game-filters.md)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import Mode, PriorMode, RankingConfig
from rankings.services.as_of import (
    build_as_of_matrix,
    compute_ranking_as_of,
    cutoff_for_week,
    is_available,
    split_availability,
)
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.game_filter import GameFilter, select_window
from rankings.services.ranking_results import build_results
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Classification, TeamSeason
from stats.services.conference_strength import CONFERENCE_STRENGTH_KEY
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON = 2031
PRIOR = SEASON - 1
YARDS = "team.total_yards"
PER_GAME = "team.total_yards_per_game"
FBS = Classification.FBS
FCS = Classification.FCS


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _kick(week: int) -> datetime:
    """Return a kickoff in this season, one week apart from Aug 30."""
    return datetime(2031, 8, 30, 19, 30, tzinfo=UTC) + timedelta(weeks=week - 1)


def _last_year(day: int) -> datetime:
    """Return a kickoff in last season, ``day`` days after Sep 1."""
    return datetime(2030, 9, 1, 19, 30, tzinfo=UTC) + timedelta(days=day)


class World:
    """Alpha and Bravo with box scores; opponents can be FBS or FCS."""

    def __init__(self, **config_fields: object) -> None:
        """Create both seasons, the config and its one per-game yards component."""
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
        self,
        year: int,
        when: datetime,
        name: str,
        yards: float,
        *,
        opponent: Classification = FBS,
        week: int = 1,
        away: bool = False,
    ) -> None:
        """Play one game for ``name`` with a total-yards box score."""
        team_season = self.seasons[name, year]
        other = TeamSeasonFactory.create(season_id=year, classification=opponent)
        home, visitor = (other, team_season) if away else (team_season, other)
        game = GameFactory.create(
            season_id=year,
            week=week,
            start_date=when,
            home_team_season=home,
            away_team_season=visitor,
        )
        TeamGameStatFactory.create(
            game=game, team_season=team_season, stat_definition=self.yards, value=yards
        )

    def per_game_of(
        self, name: str, cutoff: datetime | None
    ) -> tuple[float | None, int]:
        """Return the team's yards per game and the games counted as of ``cutoff``."""
        matrix, games = build_as_of_matrix(self.config, SEASON, [PER_GAME], cutoff)
        return matrix.get(self.ids[name], {}).get(PER_GAME), games


# --- the window rule, with no database ---------------------------------------


def test_window_takes_the_newest_n_games() -> None:
    """Newest first by kickoff; a tie goes to the higher game id."""
    current = {1: [(_kick(1), 10), (_kick(3), 30), (_kick(2), 20), (_kick(3), 31)]}
    assert select_window(current, {}, 3, False) == {1: [31, 30, 20]}


def test_window_with_fewer_games_uses_what_there_is() -> None:
    """Without reach-back a short team keeps only its current-season games."""
    current = {1: [(_kick(1), 10)]}
    prior = {1: [(_last_year(1), 5)]}
    assert select_window(current, prior, 3, False) == {1: [10]}


def test_window_reach_back_fills_with_the_newest_prior_games() -> None:
    """Prior games top the window up, newest first, never ahead of current ones."""
    current = {1: [(_kick(1), 10)]}
    prior = {1: [(_last_year(1), 5), (_last_year(9), 7), (_last_year(5), 6)]}
    assert select_window(current, prior, 3, True) == {1: [10, 7, 6]}


def test_window_reach_back_leaves_full_teams_alone() -> None:
    """A team that already has N current games reads nothing from last season."""
    current = {1: [(_kick(w), w) for w in (1, 2, 3)]}
    prior = {1: [(_last_year(1), 5)]}
    assert select_window(current, prior, 2, True) == {1: [3, 2]}


def test_window_reach_back_can_rank_a_team_with_no_current_games() -> None:
    """Early in a season a team with only last year's games still gets a window."""
    assert select_window({}, {2: [(_last_year(1), 5)]}, 2, True) == {2: [5]}
    assert select_window({}, {2: [(_last_year(1), 5)]}, 2, False) == {}


# --- FBS-only -----------------------------------------------------------------


def test_fbs_only_drops_games_against_fcs_opponents() -> None:
    """Only games against FBS opponents are summed, home or away."""
    world = World(fbs_opponents_only=True)
    world.play(SEASON, _kick(1), "Alpha", 600, opponent=FCS)
    world.play(SEASON, _kick(2), "Alpha", 300, week=2)
    world.play(SEASON, _kick(3), "Alpha", 500, week=3, away=True)
    world.play(SEASON, _kick(4), "Alpha", 900, opponent=FCS, week=4, away=True)
    value, games = world.per_game_of("Alpha", None)
    assert value == pytest.approx(400.0)
    assert games == 2


def test_without_the_option_every_game_counts() -> None:
    """The same games give a different answer with the option off."""
    world = World()
    world.play(SEASON, _kick(1), "Alpha", 600, opponent=FCS)
    world.play(SEASON, _kick(2), "Alpha", 300, week=2)
    assert world.per_game_of("Alpha", None) == (pytest.approx(450.0), 2)


def test_fbs_status_is_the_opponents_in_that_games_season() -> None:
    """A team that moved up is FCS in last season's game and FBS in this one's."""
    world = World(fbs_opponents_only=True, prior_mode=PriorMode.FULL)
    world.play(PRIOR, _last_year(1), "Alpha", 100, opponent=FCS)
    world.play(PRIOR, _last_year(8), "Alpha", 500)
    world.play(SEASON, _kick(1), "Alpha", 300)
    value, _games = world.per_game_of("Alpha", _kick(3))
    # Last year's FCS game is not blended in: (300 + 500) / (1 + 1).
    assert value == pytest.approx(400.0)


# --- last N -------------------------------------------------------------------


def test_last_n_uses_each_teams_newest_games() -> None:
    """Four games, N=2: the average of the last two."""
    world = World(last_n_games=2)
    for week, yards in enumerate((100, 200, 300, 400), start=1):
        world.play(SEASON, _kick(week), "Alpha", yards, week=week)
    assert world.per_game_of("Alpha", None) == (pytest.approx(350.0), 2)


def test_last_n_counts_playoff_and_bowl_games_by_kickoff() -> None:
    """A bowl is just a later game: it is in the window if it is among the newest."""
    world = World(last_n_games=2)
    world.play(SEASON, _kick(1), "Alpha", 100)
    world.play(SEASON, _kick(2), "Alpha", 200, week=2)
    bowl = _kick(2) + timedelta(days=120)
    world.play(SEASON, bowl, "Alpha", 600, week=1)
    assert world.per_game_of("Alpha", None) == (pytest.approx(400.0), 2)


def test_last_n_is_applied_after_the_fbs_filter() -> None:
    """The last two FBS games, skipping an FCS game in between."""
    world = World(last_n_games=2, fbs_opponents_only=True)
    world.play(SEASON, _kick(1), "Alpha", 100)
    world.play(SEASON, _kick(2), "Alpha", 200, week=2)
    world.play(SEASON, _kick(3), "Alpha", 300, week=3)
    world.play(SEASON, _kick(4), "Alpha", 999, week=4, opponent=FCS)
    assert world.per_game_of("Alpha", None) == (pytest.approx(250.0), 2)


def test_team_with_fewer_than_n_games_uses_all_of_them_by_default() -> None:
    """Off by default: only this season, and only the games a team has."""
    world = World(last_n_games=3)
    world.play(PRIOR, _last_year(1), "Alpha", 100)
    world.play(PRIOR, _last_year(8), "Alpha", 200)
    world.play(SEASON, _kick(1), "Alpha", 500)
    assert world.per_game_of("Alpha", _kick(3)) == (pytest.approx(500.0), 1)


def test_team_with_fewer_than_n_games_reaches_back_when_asked() -> None:
    """On: last season's newest games make up the number."""
    world = World(last_n_games=3, last_n_reach_back=True)
    world.play(PRIOR, _last_year(1), "Alpha", 100)
    world.play(PRIOR, _last_year(8), "Alpha", 200)
    world.play(PRIOR, _last_year(-5), "Alpha", 9000)  # too old for the window
    world.play(SEASON, _kick(1), "Alpha", 500)
    value, games = world.per_game_of("Alpha", _kick(3))
    assert value == pytest.approx((500 + 200 + 100) / 3)
    assert games == 3


def test_reach_back_does_nothing_for_a_team_with_n_games() -> None:
    """Teams with a full window never read last season, whatever the option."""
    world = World(last_n_games=2, last_n_reach_back=True)
    world.play(PRIOR, _last_year(1), "Alpha", 9000)
    world.play(SEASON, _kick(1), "Alpha", 100)
    world.play(SEASON, _kick(2), "Alpha", 300, week=2)
    assert world.per_game_of("Alpha", _kick(4)) == (pytest.approx(200.0), 2)


def test_reach_back_respects_the_fbs_filter_in_last_seasons_games() -> None:
    """Last season's FCS games are skipped too, using last season's divisions."""
    world = World(last_n_games=2, last_n_reach_back=True, fbs_opponents_only=True)
    world.play(PRIOR, _last_year(1), "Alpha", 100)
    world.play(PRIOR, _last_year(8), "Alpha", 9000, opponent=FCS)
    world.play(SEASON, _kick(1), "Alpha", 300)
    assert world.per_game_of("Alpha", _kick(3)) == (pytest.approx(200.0), 2)


def test_reach_back_ranks_week_one_from_last_season() -> None:
    """At the first cutoff nothing has been played, so the window is all last year."""
    world = World(last_n_games=2, last_n_reach_back=True)
    world.play(PRIOR, _last_year(1), "Alpha", 500)
    world.play(PRIOR, _last_year(8), "Alpha", 700)
    world.play(PRIOR, _last_year(1), "Bravo", 300)
    world.play(SEASON, _kick(1), "Alpha", 1)  # the week-1 game itself
    cutoff = cutoff_for_week(SEASON, "regular", 1)
    assert cutoff is not None
    ranked = compute_ranking_as_of(world.config, cutoff, use_cache=False).result
    assert ranked is not None
    assert [s.team_id for s in ranked.scores] == [
        world.ids["Alpha"],
        world.ids["Bravo"],
    ]


# --- no lookahead -------------------------------------------------------------


@pytest.mark.parametrize("reach_back", [False, True])
def test_no_lookahead_games_at_or_after_the_cutoff_change_nothing(
    reach_back: bool,
) -> None:
    """A game at the cutoff, or later, never enters the window (model-integrity)."""
    world = World(last_n_games=2, last_n_reach_back=reach_back, fbs_opponents_only=True)
    world.play(PRIOR, _last_year(1), "Alpha", 400)
    world.play(SEASON, _kick(1), "Alpha", 100)
    world.play(SEASON, _kick(2), "Bravo", 1, week=2)  # makes week 2 start here
    cutoff = cutoff_for_week(SEASON, "regular", 2)
    assert cutoff is not None
    before = build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)
    world.play(SEASON, cutoff, "Alpha", 9999, week=2)  # kicks off at the cutoff
    world.play(SEASON, _kick(5), "Alpha", 9999, week=5)
    world.play(PRIOR, cutoff + timedelta(days=400), "Alpha", 9999)  # a future "prior"
    after = build_as_of_matrix(world.config, SEASON, [PER_GAME], cutoff)
    assert after == before


def test_season_to_date_reads_every_game_played() -> None:
    """With no cutoff the newest games count, so a ranking is never stale."""
    world = World(last_n_games=1)
    world.play(SEASON, _kick(1), "Alpha", 100)
    assert world.per_game_of("Alpha", None)[0] == pytest.approx(100.0)
    world.play(SEASON, _kick(2), "Alpha", 700, week=2)
    assert world.per_game_of("Alpha", None)[0] == pytest.approx(700.0)


# --- availability and caching -------------------------------------------------


def test_stats_without_a_game_source_are_left_out() -> None:
    """A game filter cannot follow season-only stats or conference strength."""
    assert is_available(CONFERENCE_STRENGTH_KEY)
    assert not is_available(CONFERENCE_STRENGTH_KEY, filtered=True)
    available, unavailable = split_availability(
        [PER_GAME, "team.points_allowed", CONFERENCE_STRENGTH_KEY], filtered=True
    )
    assert available == [PER_GAME]
    assert unavailable == ["team.points_allowed", CONFERENCE_STRENGTH_KEY]


def test_cache_is_per_filter_and_a_to_date_result_is_cached() -> None:
    """Changing a filter never serves another setting's cached result."""
    world = World()
    world.play(SEASON, _kick(1), "Alpha", 100, opponent=FCS)
    world.play(SEASON, _kick(1), "Bravo", 300)
    first = compute_ranking_as_of(world.config, None)
    assert not first.from_cache
    assert compute_ranking_as_of(world.config, None).from_cache
    world.config.fbs_opponents_only = True
    world.config.save()
    filtered = compute_ranking_as_of(world.config, None)
    assert not filtered.from_cache
    assert filtered.games_counted == 1


# --- hash, model rules, fork --------------------------------------------------


def test_hash_changes_with_the_filters_and_ignores_an_idle_reach_back() -> None:
    """Off keeps the old hash; reach-back without a window does not change it."""
    config = RankingConfigFactory.create()
    plain = compute_config_hash(config)
    config.last_n_reach_back = True
    assert compute_config_hash(config) == plain
    config.last_n_reach_back = False
    config.fbs_opponents_only = True
    fbs = compute_config_hash(config)
    config.last_n_games = 4
    windowed = compute_config_hash(config)
    config.last_n_reach_back = True
    assert len({plain, fbs, windowed, compute_config_hash(config)}) == 4


def test_game_filter_canonical_form() -> None:
    """The canonical form is None when off and drops an idle reach-back."""
    assert GameFilter().canonical() is None
    assert GameFilter(fbs_only=True).canonical() == {"fbs_only": True, "last_n": None}
    assert GameFilter(last_n=3, reach_back=True).canonical() == {
        "fbs_only": False,
        "last_n": 3,
        "reach_back": True,
    }


def test_reach_back_needs_a_window() -> None:
    """Reach-back with no N is a mistake the model reports."""
    config = RankingConfigFactory.build(last_n_reach_back=True)
    with pytest.raises(ValidationError) as error:
        config.clean()
    assert "last_n_reach_back" in error.value.message_dict


def test_last_n_and_the_prior_blend_do_not_combine() -> None:
    """Both pull in last season, so a recipe may use only one of them."""
    config = RankingConfigFactory.build(last_n_games=4, prior_mode=PriorMode.FULL)
    with pytest.raises(ValidationError) as error:
        config.clean()
    assert "last_n_games" in error.value.message_dict


def test_fbs_only_can_combine_with_the_prior_blend() -> None:
    """FBS-only is a filter on games, so it blends with last season cleanly."""
    RankingConfigFactory.build(
        fbs_opponents_only=True, prior_mode=PriorMode.FULL
    ).clean()


def test_game_filters_do_not_apply_to_points_rankings() -> None:
    """A points ranking has its own rules; filters there are refused."""
    config = RankingConfigFactory.build(mode=Mode.POINTS, fbs_opponents_only=True)
    with pytest.raises(ValidationError):
        config.clean()


def test_fork_copies_the_filters() -> None:
    """A fork keeps the recipe, filters included."""
    source = RankingConfigFactory.create(
        fbs_opponents_only=True, last_n_games=5, last_n_reach_back=True
    )
    fork = fork_ranking(UserFactory.create(), source)
    assert (fork.fbs_opponents_only, fork.last_n_games, fork.last_n_reach_back) == (
        True,
        5,
        True,
    )


# --- results page and builder -------------------------------------------------


def test_results_page_is_built_from_box_scores_season_to_date() -> None:
    """A filtered ranking's latest week is as-of with no cutoff, and says so."""
    world = World(fbs_opponents_only=True)
    world.play(SEASON, _kick(1), "Alpha", 100, opponent=FCS)
    world.play(SEASON, _kick(1), "Bravo", 300)
    world.play(SEASON, _kick(2), "Alpha", 200, week=2)
    results = build_results(world.config)
    assert results.as_of is not None
    assert results.as_of.to_date
    assert results.as_of.games_counted == 2
    assert [row.team for row in results.rows] == ["Bravo", "Alpha"]
    assert "FBS" in results.filter_note


def test_unfiltered_results_note_is_empty() -> None:
    """A ranking without filters shows no filter sentence."""
    world = World()
    world.play(SEASON, _kick(1), "Alpha", 100)
    assert build_results(world.config).filter_note == ""


def _options(**extra: str) -> dict[str, str]:
    """Return a valid set of posted builder options."""
    return {
        "title": "Filtered",
        "season": str(SEASON),
        "cohort": "fbs",
        "conference": "",
        "normalization": "zscore",
        "missing_policy": "exclude",
        "visibility": "link_only",
    } | extra


def test_form_without_the_fields_keeps_every_game() -> None:
    """An older post that omits the options saves with no filter."""
    SeasonFactory.create(year=SEASON)
    form = RankingBuilderForm(_options())
    assert form.is_valid(), form.errors
    assert not form.instance.has_game_filter


def test_form_saves_the_filters() -> None:
    """The builder form accepts the three options."""
    SeasonFactory.create(year=SEASON)
    form = RankingBuilderForm(
        _options(fbs_opponents_only="on", last_n_games="4", last_n_reach_back="on")
    )
    assert form.is_valid(), form.errors
    assert form.instance.last_n_games == 4
    assert form.instance.last_n_reach_back


def test_form_rejects_last_n_with_a_prior_blend() -> None:
    """The model's rule shows up as a field error in the builder."""
    SeasonFactory.create(year=SEASON)
    form = RankingBuilderForm(_options(last_n_games="4", prior_mode="full"))
    assert not form.is_valid()
    assert "last_n_games" in form.errors


def test_builder_page_shows_the_game_filter_section() -> None:
    """The new-ranking page offers the options, with accessible labels."""
    SeasonFactory.create(year=SEASON)
    user = UserFactory.create()
    client = Client()
    assert client.login(username=user.username, password=DEFAULT_PASSWORD)
    body = client.get(reverse("rankings:new")).content.decode()
    assert "Which games count" in body
    assert "Each team&#x27;s last N games" in body


def test_filtered_config_is_a_ranking_config() -> None:
    """Sanity: has_game_filter reads both options."""
    assert not RankingConfig().has_game_filter
    assert RankingConfig(fbs_opponents_only=True).has_game_filter
    assert RankingConfig(last_n_games=3).has_game_filter
