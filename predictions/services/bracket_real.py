"""The real bracket: who played whom in each round and who won.

Everything here is read from games already synced, so it never calls CFBD. The
real matchup of a slot is made from the field's seeds and the real winners of
the slots that feed it. The game is the postseason game between those two
teams. A slot stays unknown until its feeders have a winner.
"""

import logging
from dataclasses import dataclass

from predictions.models import PlayoffField, PlayoffSeed
from predictions.services.bracket_formats import BracketFormat
from stats.models import Game, SeasonType

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RealSlot:
    """One slot as it really played out.

    ``home`` and ``away`` are team season ids, the better seed first, and
    ``away`` stays None, and ``home`` may hold the one known team, until both feeders have a winner. ``winner`` is None until the game
    is over.
    """

    slot: str
    round: int
    home: int | None
    away: int | None
    game: Game | None
    winner: int | None


def field_seeds(field: PlayoffField) -> dict[int, int]:
    """Return the field's seeds as ``{seed: team season id}``."""
    return {
        seed.seed: seed.team_season_id
        for seed in PlayoffSeed.objects.filter(field=field)
    }


def game_winner(game: Game) -> int | None:
    """Return the winning team season id of a finished, scored game, else None."""
    if (
        not game.completed
        or game.cancelled
        or game.home_points is None
        or game.away_points is None
        or game.home_points == game.away_points
    ):
        return None
    if game.home_points > game.away_points:
        return game.home_team_season_id
    return game.away_team_season_id


def postseason_games(field: PlayoffField) -> list[Game]:
    """Return the season's postseason games between two teams of the field."""
    teams = [seed.team_season_id for seed in PlayoffSeed.objects.filter(field=field)]
    return list(
        Game.objects.filter(
            season_id=field.season_id,
            season_type=SeasonType.POSTSEASON,
            home_team_season_id__in=teams,
            away_team_season_id__in=teams,
            cancelled=False,
            missing_from_feed=False,
        )
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "cfbd_id")
    )


def order_by_seed(first: int, second: int, seed_of: dict[int, int]) -> tuple[int, int]:
    """Return the two team season ids with the better (lower) seed first."""
    if seed_of[first] <= seed_of[second]:
        return first, second
    return second, first


def real_bracket(field: PlayoffField, fmt: BracketFormat) -> dict[str, RealSlot]:
    """Return each slot's real matchup, game and winner, keyed by slot id."""
    seeds = field_seeds(field)
    seed_of = {team: seed for seed, team in seeds.items()}
    games = postseason_games(field)
    by_pair: dict[frozenset[int], Game] = {}
    for game in games:
        # A rematch is not possible in one bracket; the latest game wins if a
        # feed ever holds two.
        by_pair[frozenset((game.home_team_season_id, game.away_team_season_id))] = game
    results: dict[str, RealSlot] = {}
    for slot in fmt.ordered_slots():
        teams: list[int | None] = []
        for side in slot.sides:
            if side.seed is not None:
                teams.append(seeds.get(side.seed))
            else:
                assert side.winner_of is not None  # a validated side
                teams.append(results[side.winner_of].winner)
        first, second = teams
        if first is None or second is None:
            # Only one team is known so far: show it, with no game yet.
            results[slot.id] = RealSlot(
                slot.id, slot.round, first or second, None, None, None
            )
            continue
        home, away = order_by_seed(first, second, seed_of)
        game = by_pair.get(frozenset((home, away)))
        results[slot.id] = RealSlot(
            slot.id,
            slot.round,
            home,
            away,
            game,
            game_winner(game) if game is not None else None,
        )
    return results
