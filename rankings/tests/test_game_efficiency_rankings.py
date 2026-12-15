"""Efficiency stats under game filters and as-of weeks (#578, docs/game-efficiency.md)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache

from rankings.services.as_of import (
    build_as_of_matrix,
    compute_ranking_as_of,
    is_available,
    split_availability,
)
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Classification, StatDefinition
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON = 2031
SUCCESS = "team.off_success_rate"
PPA = "team.off_ppa"
NET_PPA = "team.net_ppa"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _kick(week: int) -> datetime:
    """Return a kickoff in the test season, one week apart."""
    return datetime(2031, 8, 30, 19, 30, tzinfo=UTC) + timedelta(weeks=week - 1)


class World:
    """Alpha and Bravo, with per-game efficiency counts that tests add."""

    def __init__(self, stat_key: str = SUCCESS, **config_fields: object) -> None:
        """Create the season, both teams and a one-component ranking."""
        seed_stat_definitions()
        self.season = SeasonFactory.create(year=SEASON)
        self.config = RankingConfigFactory.create(season=self.season, **config_fields)
        self.stat_key = stat_key
        RankingComponentFactory.create(
            config=self.config,
            stat=StatDefinition.objects.get(key=stat_key),
            weight=Decimal(1),
        )
        self.ids: dict[str, int] = {}
        self.seasons = {}
        for name in ("Alpha", "Bravo"):
            team = TeamFactory.create(school=name)
            self.ids[name] = team.pk
            self.seasons[name] = TeamSeasonFactory.create(season=self.season, team=team)

    def play(
        self,
        week: int,
        name: str,
        counts: dict[str, float],
        *,
        opponent: str = Classification.FBS,
    ) -> None:
        """Play one game for ``name`` and store its efficiency ``counts``."""
        other = TeamSeasonFactory.create(season_id=SEASON, classification=opponent)
        game = GameFactory.create(
            season_id=SEASON,
            week=week,
            start_date=_kick(week),
            home_team_season=self.seasons[name],
            away_team_season=other,
        )
        for key, value in counts.items():
            TeamGameStatFactory.create(
                game=game,
                team_season=self.seasons[name],
                stat_definition=StatDefinition.objects.get(key=key),
                value=value,
            )

    def value(self, name: str, cutoff: datetime | None = None) -> float | None:
        """Return the team's stat value as of ``cutoff``."""
        matrix, _games = build_as_of_matrix(
            self.config, SEASON, [self.stat_key], cutoff
        )
        return matrix.get(self.ids[name], {}).get(self.stat_key)


def _success(plays: float, successful: float) -> dict[str, float]:
    """Return the counts behind one game's success rate."""
    return {"team.off_plays": plays, "team.off_successful_plays": successful}


def test_unavailable_until_counts_are_stored() -> None:
    """Without stored counts a filtered ranking cannot use the stat, as before."""
    seed_stat_definitions()
    assert not is_available(SUCCESS, filtered=True)
    assert split_availability([SUCCESS], filtered=True) == ([], [SUCCESS])


def test_available_once_counts_exist() -> None:
    """Stored counts make the rates and the stats derived from them available."""
    world = World()
    world.play(1, "Alpha", _success(70, 35))
    assert is_available(SUCCESS, filtered=True)
    assert is_available("team.off_havoc_total", filtered=True) is False
    # Net PPA also needs the defensive PPA counts, which are not stored yet.
    assert not is_available(NET_PPA, filtered=True)
    world.play(
        2,
        "Alpha",
        {
            "team.off_plays": 60,
            "team.def_plays": 60,
            "team.off_total_ppa": 6,
            "team.def_total_ppa": 3,
        },
    )
    assert is_available(NET_PPA, filtered=True)


def test_rate_is_the_sum_of_counts_not_the_mean_of_rates() -> None:
    """A game with more plays weighs more: (35 + 10) / (70 + 20), not (0.5 + 0.5) / 2."""
    world = World(last_n_games=5)
    world.play(1, "Alpha", _success(70, 35))
    world.play(2, "Alpha", _success(20, 10))
    assert world.value("Alpha") == pytest.approx(45 / 90)
    world.play(3, "Alpha", _success(10, 1))
    assert world.value("Alpha") == pytest.approx(46 / 100)


def test_last_n_window_reads_only_the_newest_games() -> None:
    """Last 1 uses only the latest game's counts."""
    world = World(last_n_games=1)
    world.play(1, "Alpha", _success(50, 40))
    world.play(2, "Alpha", _success(50, 10))
    assert world.value("Alpha") == pytest.approx(0.2)


def test_fbs_only_drops_fcs_games() -> None:
    """A game against an FCS opponent does not count."""
    world = World(fbs_opponents_only=True)
    world.play(1, "Alpha", _success(50, 50), opponent=Classification.FCS)
    world.play(2, "Alpha", _success(50, 20))
    assert world.value("Alpha") == pytest.approx(0.4)


def test_net_ppa_is_the_difference_of_the_two_rates() -> None:
    """Net PPA works from offensive and defensive counts under a filter."""
    world = World(NET_PPA, last_n_games=2)
    world.play(
        1,
        "Alpha",
        {
            "team.off_plays": 50,
            "team.def_plays": 50,
            "team.off_total_ppa": 10,
            "team.def_total_ppa": 5,
        },
    )
    assert world.value("Alpha") == pytest.approx(10 / 50 - 5 / 50)


def test_ppa_rate_is_missing_when_there_are_no_plays() -> None:
    """A team with no counted plays has no rate rather than a made-up zero."""
    world = World(PPA, last_n_games=1)
    world.play(1, "Alpha", {"team.off_plays": 0, "team.off_total_ppa": 0})
    assert world.value("Alpha") is None


def test_no_lookahead_later_games_do_not_change_the_rate() -> None:
    """Games at or after the cutoff are never read."""
    world = World(last_n_games=5)
    world.play(1, "Alpha", _success(50, 25))
    world.play(3, "Alpha", _success(50, 50))
    before = world.value("Alpha", _kick(3))
    world.play(4, "Alpha", _success(500, 0))
    assert before == pytest.approx(0.5)
    assert world.value("Alpha", _kick(3)) == pytest.approx(before)


def test_filtered_ranking_uses_the_stat_instead_of_failing() -> None:
    """A ranking made only of an efficiency stat is scored under a game filter."""
    world = World(last_n_games=3)
    world.play(1, "Alpha", _success(50, 40))
    world.play(1, "Bravo", _success(50, 10))
    ranked = compute_ranking_as_of(world.config, None)
    assert ranked.unavailable == ()
    assert ranked.result is not None
    top = max(ranked.result.scores, key=lambda s: s.composite)
    assert top.team_id == world.ids["Alpha"]
