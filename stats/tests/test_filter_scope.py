"""Tests for the conference and division filters constraining each other (#569)."""

import pytest

from stats.models import Classification, Conference
from stats.services.filter_scope import ALL, resolve_scope
from stats.services.team_leaderboard_page import build_team_leaderboard
from stats.tests.factories import ConferenceFactory, SeasonFactory, TeamSeasonFactory

YEAR = 2025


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
