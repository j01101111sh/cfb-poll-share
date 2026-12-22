"""Turn a bracket and the real results into rows and columns a template can draw.

Two views of the same format share one shape: the model's picked bracket, and
the real bracket as it has played out. Each is a list of round columns, each
column a list of game cards, so one template draws both and the round-by-round
list is the same data.
"""

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from predictions.models import Bracket, BracketPick
from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_grading import BracketGrade, SlotGrade, SlotStatus
from predictions.services.bracket_real import RealSlot
from stats.models import TeamSeason

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TeamCell:
    """One side of a game card. ``name`` is a placeholder until the team is known."""

    team_season_id: int | None
    seed: int | None
    name: str
    winner: bool = False


@dataclass(frozen=True, slots=True)
class GameCard:
    """One game: two sides, how it stands and a line of detail."""

    slot: str
    home: TeamCell
    away: TeamCell
    status: SlotStatus | None
    points: int
    earned: int
    detail: str
    kickoff: datetime | None = None


@dataclass(frozen=True, slots=True)
class RoundColumn:
    """One round of cards, with what a correct pick is worth."""

    number: int
    name: str
    points: int
    cards: tuple[GameCard, ...]


def school_names(ids: Iterable[int]) -> dict[int, str]:
    """Return the school name of each team season id."""
    return dict(
        TeamSeason.objects.filter(pk__in=set(ids)).values_list("pk", "team__school")
    )


def _cell(
    team: int | None,
    seed: int | None,
    names: Mapping[int, str],
    placeholder: str,
    winner: int | None,
) -> TeamCell:
    """Build one side of a card, with ``placeholder`` when the team is not known."""
    if team is None:
        return TeamCell(None, None, placeholder)
    return TeamCell(team, seed, names.get(team, "?"), winner == team)


def picked_columns(
    bracket: Bracket,
    fmt: BracketFormat,
    picks: list[BracketPick],
    grade: BracketGrade,
    names: Mapping[int, str],
) -> tuple[RoundColumn, ...]:
    """Return the model's bracket, each pick marked correct, wrong or pending."""
    by_slot = {pick.slot: pick for pick in picks}
    grades: dict[str, SlotGrade] = {item.slot: item for item in grade.slots}
    columns: list[RoundColumn] = []
    for rnd in fmt.rounds:
        cards: list[GameCard] = []
        for slot in fmt.ordered_slots():
            if slot.round != rnd.number:
                continue
            pick = by_slot[slot.id]
            slot_grade = grades[slot.id]
            chance = (
                pick.home_win_probability
                if pick.picked_team_season_id == pick.home_team_season_id
                else 1 - pick.home_win_probability
            )
            cards.append(
                GameCard(
                    slot=slot.id,
                    home=_cell(
                        pick.home_team_season_id,
                        pick.home_seed,
                        names,
                        "",
                        pick.picked_team_season_id,
                    ),
                    away=_cell(
                        pick.away_team_season_id,
                        pick.away_seed,
                        names,
                        "",
                        pick.picked_team_season_id,
                    ),
                    status=slot_grade.status,
                    points=slot_grade.points,
                    earned=slot_grade.earned,
                    detail=f"Picked with a {chance:.0%} win probability",
                )
            )
        columns.append(RoundColumn(rnd.number, rnd.name, rnd.points, tuple(cards)))
    return tuple(columns)


def real_columns(
    fmt: BracketFormat,
    real: Mapping[str, RealSlot],
    seeds: Mapping[int, int],
    names: Mapping[int, str],
) -> tuple[RoundColumn, ...]:
    """Return the real bracket as it has played so far."""
    seed_of = {team: seed for seed, team in seeds.items()}
    columns: list[RoundColumn] = []
    for rnd in fmt.rounds:
        cards: list[GameCard] = []
        for slot in fmt.ordered_slots():
            if slot.round != rnd.number:
                continue
            item = real[slot.id]
            game = item.game
            if item.winner is not None and game is not None:
                detail = (
                    f"Final: {game.home_team_season.team.school} {game.home_points}, "
                    f"{game.away_team_season.team.school} {game.away_points}"
                )
            elif game is not None and game.start_date is not None:
                detail = "Kicks off " + timezone.localtime(game.start_date).strftime(
                    "%b %-d, %H:%M %Z"
                )
            else:
                detail = "Not scheduled yet"
            cards.append(
                GameCard(
                    slot=slot.id,
                    home=_cell(
                        item.home,
                        seed_of.get(item.home) if item.home is not None else None,
                        names,
                        "To be decided",
                        item.winner,
                    ),
                    away=_cell(
                        item.away,
                        seed_of.get(item.away) if item.away is not None else None,
                        names,
                        "To be decided",
                        item.winner,
                    ),
                    status=None,
                    points=rnd.points,
                    earned=0,
                    detail=detail,
                    kickoff=game.start_date if game is not None else None,
                )
            )
        columns.append(RoundColumn(rnd.number, rnd.name, rnd.points, tuple(cards)))
    return tuple(columns)
