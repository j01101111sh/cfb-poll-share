"""Tests for the bracket pool and its clinching and elimination scenarios (#503)."""

import pytest

from accounts.tests.factories import UserFactory
from predictions.services.bracket_build import create_bracket
from predictions.services.bracket_formats import get_format
from predictions.services.bracket_pool import EntryKind, Pool, PoolRow, build_pool
from predictions.services.bracket_real import real_bracket
from predictions.services.bracket_scenarios import Fate, scenarios_ready
from predictions.tests.support_brackets import (
    LOCK_AT,
    NOW,
    build_world,
    playoff_game,
)
from predictions.tests.support_human_brackets import (
    BUST,
    CHALK,
    DAY,
    enter,
    play_through_quarterfinals,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

FMT = get_format("cfp-12")

# Chalk through the quarterfinals, then the lower seeds win both semifinals.
UPSETS = {**CHALK, "r3-top": 4, "r3-bottom": 3, "r4-final": 4}
# Chalk through the quarterfinals, the favorites win the semifinals, 2 wins it.
FINAL_TWO = {**CHALK, "r4-final": 2}


def _row(pool: Pool, label: str) -> PoolRow:
    """Return the pool row named ``label``."""
    return next(row for row in pool.rows if row.label == label)


def test_members_and_models_are_ranked_together_by_the_same_rules() -> None:
    """A member's chalk bracket and a model's chalk bracket score alike."""
    world = build_world()
    viewer = UserFactory.create()
    bracket = create_bracket(
        world.owner, world.model, world.field, now=NOW, visibility="instance_public"
    )
    enter(world, viewer, CHALK, name="Member chalk")
    enter(world, UserFactory.create(), BUST, name="Member bust")
    play_through_quarterfinals(world)
    pool = build_pool(viewer, world.field, FMT)
    chalk = _row(pool, "Member chalk")
    model = _row(pool, bracket.name)
    assert chalk.kind is EntryKind.MEMBER
    assert model.kind is EntryKind.MODEL
    assert chalk.grade.earned == model.grade.earned == 120
    assert chalk.rank == model.rank == 1  # ties share a rank
    assert _row(pool, "Member bust").rank == 3
    assert pool.chalk.earned == 120


def test_entries_not_shared_are_hidden_from_other_members() -> None:
    """A link-only entry is in its owner's table only."""
    world = build_world()
    owner, other = UserFactory.create(), UserFactory.create()
    enter(world, owner, CHALK, visibility="link_only", name="Secret")
    assert [row.label for row in build_pool(owner, world.field, FMT).rows] == ["Secret"]
    assert build_pool(other, world.field, FMT).rows == ()


def test_no_scenarios_until_the_semifinals_are_set() -> None:
    """Before the quarterfinals finish nothing is clinched or eliminated."""
    world = build_world()
    viewer = UserFactory.create()
    enter(world, viewer, CHALK)
    assert build_pool(viewer, world.field, FMT).scenarios is None
    real = real_bracket(world.field, FMT)
    assert not scenarios_ready(FMT, real)
    play_through_quarterfinals(world)
    assert scenarios_ready(FMT, real_bracket(world.field, FMT))


def test_a_leader_who_cannot_be_caught_is_clinched_and_the_rest_eliminated() -> None:
    """120 points banked beats an entry that is already out of every game."""
    world = build_world()
    viewer, loser = UserFactory.create(), UserFactory.create()
    enter(world, viewer, CHALK, name="Leader")
    enter(world, loser, BUST, name="Busted")
    play_through_quarterfinals(world)
    pool = build_pool(viewer, world.field, FMT)
    assert pool.scenarios is not None
    assert len(pool.scenarios.outcomes) == 8
    leader, busted = _row(pool, "Leader").fate, _row(pool, "Busted").fate
    assert leader is not None
    assert busted is not None
    assert leader.fate is Fate.CLINCHED
    assert busted.fate is Fate.ELIMINATED


def test_alive_entries_list_the_outcomes_that_win_them_first_place() -> None:
    """Each alive entry names the semifinal and final results it needs."""
    world = build_world()
    viewer = UserFactory.create()
    enter(world, viewer, CHALK, name="Chalk")
    enter(world, UserFactory.create(), FINAL_TWO, name="Two")
    enter(world, UserFactory.create(), UPSETS, name="Upsets")
    enter(world, UserFactory.create(), BUST, name="Busted")
    play_through_quarterfinals(world)
    pool = build_pool(viewer, world.field, FMT)
    scenarios = pool.scenarios
    assert scenarios is not None
    outcomes = scenarios.outcomes
    fates = {row.label: row.fate for row in pool.rows}
    assert all(fate is not None for fate in fates.values())
    assert fates["Busted"] is not None
    assert fates["Busted"].fate is Fate.ELIMINATED
    for label in ("Chalk", "Two", "Upsets"):
        fate = fates[label]
        assert fate is not None
        assert fate.fate is Fate.ALIVE
        assert 0 < len(fate.winning_outcomes) < 8

    def wins(label: str) -> set[str]:
        """Return the outcome descriptions in which ``label`` finishes first."""
        fate = fates[label]
        assert fate is not None
        return {outcomes[i] for i in fate.winning_outcomes}

    chalk_title = "Semifinals: Seed1; Semifinals: Seed2; Championship: Seed1"
    two_title = "Semifinals: Seed1; Semifinals: Seed2; Championship: Seed2"
    upset_title = "Semifinals: Seed4; Semifinals: Seed3; Championship: Seed4"
    assert chalk_title in wins("Chalk")
    assert chalk_title not in wins("Two")
    assert two_title in wins("Two")
    assert upset_title in wins("Upsets")
    assert upset_title not in wins("Chalk")
    # Every outcome has someone in first, so the wins cover all 8 outcomes.
    covered: set[str] = set()
    for label in ("Chalk", "Two", "Upsets"):
        covered |= wins(label)
    assert covered == set(outcomes)


def test_a_semifinal_already_played_shrinks_the_outcomes() -> None:
    """With one semifinal final, only the other semifinal and the title are open."""
    world = build_world()
    viewer = UserFactory.create()
    enter(world, viewer, CHALK, name="Chalk")
    play_through_quarterfinals(world)
    playoff_game(
        world.teams[1],
        world.teams[4],
        start=LOCK_AT + 2 * DAY,
        home_points=21,
        away_points=14,
    )
    pool = build_pool(viewer, world.field, FMT)
    assert pool.scenarios is not None
    assert len(pool.scenarios.outcomes) == 4


def test_a_finished_playoff_has_no_scenarios_left() -> None:
    """When the title game is over there is nothing left to enumerate."""
    world = build_world()
    viewer = UserFactory.create()
    enter(world, viewer, CHALK)
    play_through_quarterfinals(world)
    for better, worse in ((1, 4), (2, 3), (1, 2)):
        playoff_game(
            world.teams[better],
            world.teams[worse],
            start=LOCK_AT + 3 * DAY,
            home_points=30,
            away_points=0,
        )
    pool = build_pool(viewer, world.field, FMT)
    assert pool.scenarios is None
    assert pool.rows[0].grade.earned == 280
