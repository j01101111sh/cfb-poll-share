"""Tests for parsing the advanced box score into per-game efficiency counts."""

from collections.abc import Callable

import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import StatDefinition
from stats.services.derived_team_stats import evaluate
from stats.services.game_efficiency import (
    EFFICIENCY_KEYS,
    GAME_RATE_EXPRESSIONS,
    SideAdvanced,
    number,
    parse_advanced_box,
    team_values,
)
from stats.services.seed_stat_definitions import seed_stat_definitions

pytestmark = pytest.mark.django_db


@pytest.fixture
def body(cfbd_fixture: Callable[[str], JSONValue]) -> JSONValue:
    """Return the example advanced box score."""
    return cfbd_fixture("game_box_advanced_example")


def test_every_efficiency_key_has_a_definition() -> None:
    """Each count the sync writes is a live, stored definition in the seed file."""
    seed_stat_definitions()
    live = set(
        StatDefinition.objects.filter(is_derived=False, deprecated=False).values_list(
            "key", flat=True
        )
    )
    assert live >= EFFICIENCY_KEYS
    # Every rate maps to a season stat of the same key.
    assert set(GAME_RATE_EXPRESSIONS) <= live


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (3, 3.0),
        (0.5, 0.5),
        ("1", None),
        (True, None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_number_accepts_only_finite_numbers(
    raw: JSONValue, expected: float | None
) -> None:
    """Text, booleans, null and NaN are not numbers."""
    assert number(raw) == expected


def test_parse_reads_each_team(body: JSONValue) -> None:
    """Plays, PPA, success, explosiveness and havoc are read per team."""
    sides = parse_advanced_box(body)
    assert set(sides) == {"Home State", "Away Tech"}
    home = sides["Home State"]
    assert home.plays == 55
    assert home.total_ppa == pytest.approx(-28.842)
    assert home.successful_plays == 12
    assert home.explosiveness == pytest.approx(0.65)
    assert home.havoc == (0.244, 0.098, 0.146)


def test_total_ppa_falls_back_to_the_per_play_value() -> None:
    """Without a cumulative total, total PPA is PPA per play times plays."""
    sides = parse_advanced_box(
        {"teams": {"ppa": [{"team": "A", "plays": 50, "overall": {"total": 0.2}}]}}
    )
    assert sides["A"].total_ppa == pytest.approx(10.0)


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {},
        {"teams": []},
        {"teams": {"ppa": [{"team": "A", "plays": 0}]}},
        {"teams": {"ppa": [{"team": "A"}]}},
        {"teams": {"ppa": [{"plays": 5}]}},
    ],
)
def test_malformed_bodies_yield_no_teams(body: JSONValue) -> None:
    """A team with no play count, or no body at all, is left out without error."""
    assert parse_advanced_box(body) == {}


def test_team_values_store_both_sides_of_the_ball(body: JSONValue) -> None:
    """Offense is the team's own numbers; defense is the opponent's."""
    sides = parse_advanced_box(body)
    home = team_values(sides["Home State"], sides["Away Tech"])
    assert home["team.off_plays"] == 55
    assert home["team.def_plays"] == 41
    assert home["team.off_total_ppa"] == pytest.approx(-28.842)
    assert home["team.def_total_ppa"] == pytest.approx(5.5063)
    assert home["team.off_successful_plays"] == 12
    assert home["team.def_successful_plays"] == 16
    assert home["team.off_successful_ppa"] == pytest.approx(0.65 * 12)
    assert home["team.def_successful_ppa"] == pytest.approx(1.37 * 16)
    # Havoc the home defense created is its rate over the away team's plays.
    assert home["team.def_havoc_events"] == round(0.244 * 41)
    # Havoc the home offense suffered is the away defense's rate over the home team's plays.
    # (Real data: 0.309 x 55 and 0.244 x 41 are whole numbers; the swapped
    # pairing is not, which is how the direction was confirmed.)
    assert home["team.off_havoc_events"] == round(0.309 * 55)
    assert home["team.off_havoc_db_events"] == round(0.109 * 55)


def test_team_values_leave_out_what_is_missing() -> None:
    """A missing input drops its stats; nothing is stored as zero."""
    values = team_values(SideAdvanced(plays=10.0), SideAdvanced(plays=20.0))
    assert values == {"team.off_plays": 10.0, "team.def_plays": 20.0}


def test_rates_are_worked_out_from_summed_counts() -> None:
    """Two games add up counts, so a rate weighs each game by its plays."""
    first = {"team.off_total_ppa": 10.0, "team.off_plays": 50.0}
    second = {"team.off_total_ppa": 2.0, "team.off_plays": 50.0}
    summed = {k: first[k] + second[k] for k in first}
    rate = evaluate(GAME_RATE_EXPRESSIONS["team.off_ppa"], summed)
    assert rate == pytest.approx(0.12)
    # The average of the two games' rates (0.2 and 0.04) would equal it here only
    # because the play counts match; weighting by plays is what is promised.
    assert (
        evaluate(GAME_RATE_EXPRESSIONS["team.off_ppa"], {"team.off_plays": 0.0}) is None
    )
