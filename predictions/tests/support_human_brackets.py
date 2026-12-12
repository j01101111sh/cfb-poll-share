"""Shared setup for the hand-made bracket and pool tests (#503)."""

from datetime import timedelta

from accounts.models import User
from predictions.models import HumanBracket
from predictions.services.human_bracket import save_entry
from predictions.tests.support_brackets import (
    LOCK_AT,
    NOW,
    BracketWorld,
    playoff_game,
)
from rankings.models import Visibility

DAY = timedelta(days=1)

# Slot to the seed picked, for a bracket where the better seed always wins.
CHALK: dict[str, int] = {
    "r1-5v12": 5,
    "r1-6v11": 6,
    "r1-7v10": 7,
    "r1-8v9": 8,
    "r2-1": 1,
    "r2-2": 2,
    "r2-3": 3,
    "r2-4": 4,
    "r3-top": 1,
    "r3-bottom": 2,
    "r4-final": 1,
}

# Every game a loss: the lower seed picked in rounds one and two, then its path.
BUST: dict[str, int] = {
    "r1-5v12": 12,
    "r1-6v11": 11,
    "r1-7v10": 10,
    "r1-8v9": 9,
    "r2-1": 9,
    "r2-2": 10,
    "r2-3": 11,
    "r2-4": 12,
    "r3-top": 9,
    "r3-bottom": 10,
    "r4-final": 9,
}


def seed_picks(world: BracketWorld, seeds: dict[str, int]) -> dict[str, int]:
    """Turn slot-to-seed picks into slot-to-team-season-id picks."""
    return {slot: world.teams[seed].pk for slot, seed in seeds.items()}


def enter(
    world: BracketWorld,
    user: User,
    seeds: dict[str, int],
    *,
    visibility: str = Visibility.INSTANCE_PUBLIC,
    name: str = "",
) -> HumanBracket:
    """Save a hand-made bracket for ``user`` at ``NOW``, shared with the instance."""
    return save_entry(
        user,
        world.field,
        seed_picks(world, seeds),
        name=name,
        visibility=visibility,
        now=NOW,
    ).bracket


def play_through_quarterfinals(world: BracketWorld) -> None:
    """Play rounds one and two, the better seed winning every game."""
    for better, worse in (
        (5, 12),
        (6, 11),
        (7, 10),
        (8, 9),
        (1, 8),
        (2, 7),
        (3, 6),
        (4, 5),
    ):
        playoff_game(
            world.teams[better],
            world.teams[worse],
            start=LOCK_AT + DAY,
            home_points=30,
            away_points=3,
        )
