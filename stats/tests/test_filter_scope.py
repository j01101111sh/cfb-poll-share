"""Tests for the conference and division filters constraining each other (#569)."""

import pytest

from stats.models import Classification, Conference, TeamSeason
from stats.services.filter_scope import ALL, POWER_4, resolve_scope
from stats.services.leaderboard import LeaderboardQuery, run_leaderboard
from stats.services.team_leaderboard_page import build_team_leaderboard
from stats.tests.factories import (
    ConferenceFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

YEAR = 2025

pytestmark = pytest.mark.django_db


@pytest.fixture
def conferences(db: None) -> tuple[Conference, Conference]:
    """Return a Big Ten (FBS) and a SWAC (FCS) conference with one team each."""
    season = SeasonFactory.create(year=YEAR)
    big_ten = ConferenceFactory.create(name="Big Ten")
    swac = ConferenceFactory.create(name="SWAC")
    TeamSeasonFactory.create(
        season=season, conference=big_ten, classification=Classification.FBS
    )
    TeamSeasonFactory.create(
        season=season, conference=swac, classification=Classification.FCS
    )
    return big_ten, swac


def test_division_narrows_the_conference_list(
    conferences: tuple[Conference, Conference],
) -> None:
    """FCS lists only FCS conferences."""
    scope = resolve_scope(YEAR, "fcs", None)
    assert [c.name for c in scope.conferences] == ["SWAC"]


def test_conference_narrows_the_division_list(
    conferences: tuple[Conference, Conference],
) -> None:
    """Picking Big Ten offers only FBS."""
    scope = resolve_scope(YEAR, "all", str(conferences[0].pk))
    assert scope.conference == conferences[0]
    assert scope.division == "fbs"
    assert [value for value, _ in scope.divisions] == ["fbs"]


def test_impossible_combination_clears_the_conference(
    conferences: tuple[Conference, Conference],
) -> None:
    """A hand-edited Big Ten plus FCS keeps the division and drops the conference."""
    scope = resolve_scope(YEAR, "fcs", str(conferences[0].pk))
    assert scope.conference is None
    assert scope.division == "fcs"
    assert [value for value, _ in scope.divisions][-1] == ALL


def test_missing_division_follows_the_conference(
    conferences: tuple[Conference, Conference],
) -> None:
    """A link to an FCS conference with no division shows that division."""
    scope = resolve_scope(YEAR, None, str(conferences[1].pk))
    assert scope.division == "fcs"
    assert scope.conference == conferences[1]


def test_junk_values_fall_back(conferences: tuple[Conference, Conference]) -> None:
    """Unknown values never raise."""
    scope = resolve_scope(YEAR, "zzz", "abc")
    assert scope.division == "fbs"
    assert scope.conference is None


def test_page_form_offers_matching_choices(
    conferences: tuple[Conference, Conference],
) -> None:
    """The built form's selects reflect the resolved scope."""
    view = build_team_leaderboard(
        {"season": str(YEAR), "conference": str(conferences[0].pk), "division": "fcs"}
    )
    division = view.form.fields["division"]
    assert view.form.initial["conference"] == ""
    assert view.form.initial["division"] == "fcs"
    assert getattr(division, "choices", None)


def _team(season: int, name: str, conference_cfbd_id: int, cfbd_id: int) -> None:
    """Create a team named ``name`` in a conference with ``conference_cfbd_id``."""
    conference = ConferenceFactory.create(cfbd_id=conference_cfbd_id, name=name)
    TeamSeasonFactory.create(
        season=SeasonFactory.create(year=season),
        team=TeamFactory.create(school=name, cfbd_id=cfbd_id),
        conference=conference,
    )


def _p4_names(season: int) -> list[str]:
    """Return the teams a Power 4 team leaderboard ranks in ``season``."""
    stat = StatDefinitionFactory.create(key="team.test_stat", short_label="T")
    for team_season in TeamSeason.objects.filter(season_id=season):
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=1
        )
    scope = resolve_scope(season, None, POWER_4)
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=season,
            sort_key=stat.key,
            filters=scope.leaderboard_filters(),
        )
    )
    return sorted(row.name for row in page.rows)


@pytest.mark.parametrize(
    ("season", "expected"),
    [
        # The Pac-12 counts through 2023, Notre Dame (independent) always, the Mountain West never.
        (2023, ["Big Ten U", "Notre Dame", "Pac U"]),
        (2024, ["Big Ten U", "Notre Dame"]),
    ],
)
def test_power_4_follows_the_season(season: int, expected: list[str]) -> None:
    """P4 reads the shared definition: the Pac-12 only through 2023 (#573)."""
    _team(season, "Big Ten U", 5, 1001)
    _team(season, "Pac U", 9, 1002)
    _team(season, "MWC U", 17, 1003)
    _team(season, "Notre Dame", 99, 87)
    assert _p4_names(season) == expected


def test_power_4_is_offered_for_fbs_and_all_but_not_fcs(
    conferences: tuple[Conference, Conference],
) -> None:
    """The option is FBS only, and it pins the division to FBS."""
    assert resolve_scope(YEAR, "fbs", None).offer_power_4
    assert resolve_scope(YEAR, "all", None).offer_power_4
    assert not resolve_scope(YEAR, "fcs", None).offer_power_4
    scope = resolve_scope(YEAR, "all", POWER_4)
    assert scope.power_4
    assert scope.division == "fbs"
    assert [v for v, _ in scope.divisions] == ["fbs"]
    assert scope.conference_value == POWER_4
    assert (POWER_4, "Power 4") in scope.conference_choices()


def test_power_4_with_fcs_is_dropped(
    conferences: tuple[Conference, Conference],
) -> None:
    """A hand-edited FCS plus P4 keeps FCS and drops P4."""
    scope = resolve_scope(YEAR, "fcs", POWER_4)
    assert not scope.power_4
    assert scope.division == "fcs"
    assert (POWER_4, "Power 4") not in scope.conference_choices()


def test_page_form_selects_power_4(conferences: tuple[Conference, Conference]) -> None:
    """The built form shows P4 as the chosen conference."""
    # A season is offered only once it has stats.
    TeamSeasonStatFactory.create(
        team_season=TeamSeason.objects.filter(season_id=YEAR).first()
    )
    view = build_team_leaderboard({"season": str(YEAR), "conference": POWER_4})
    assert view.form.initial["conference"] == POWER_4
    assert view.form.initial["division"] == "fbs"
