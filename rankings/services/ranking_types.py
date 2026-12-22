"""The kinds of ranking a member can start, listed once for every entry point.

The "New ranking" menu and the "Start from a type" grid on the rankings page
both read this list, so they cannot drift apart.
"""

from dataclasses import dataclass

from core.services import features


@dataclass(frozen=True, slots=True, kw_only=True)
class RankingType:
    """One way to build a ranking: what to call it and where it starts."""

    label: str
    description: str
    url_name: str
    # Name of the switchable feature that owns the builder; "" is always on.
    feature: str = ""


# In the order the menu shows them; the first is the default.
RANKING_TYPES: tuple[RankingType, ...] = (
    RankingType(
        label="Weighted",
        description="Mix stats with weights. The usual start.",
        url_name="rankings:new",
    ),
    RankingType(
        label="Game points",
        description="Score each game: wins, yards, turnovers.",
        url_name="rankings:new_points",
        feature="ranking_points",
    ),
    RankingType(
        label="Formula",
        description="Write the arithmetic yourself.",
        url_name="rankings:new_formula",
        feature="ranking_formula",
    ),
    RankingType(
        label="Multi-step",
        description="Rank offense and defense, then combine.",
        url_name="rankings:new_stages",
        feature="ranking_stages",
    ),
    RankingType(
        label="Hand-ordered",
        description="Order up to 25 teams yourself.",
        url_name="rankings:new_manual",
        feature="ranking_manual",
    ),
    RankingType(
        label="Consensus",
        description="Merge polls and computer ratings.",
        url_name="rankings:new_consensus",
        feature="ranking_consensus",
    ),
)


def available_ranking_types() -> tuple[RankingType, ...]:
    """Return the types whose feature is switched on, in menu order."""
    return tuple(
        kind
        for kind in RANKING_TYPES
        if not kind.feature or features.is_enabled(kind.feature)
    )
