"""A hash of a game's final score, to tell when a result changed."""

import hashlib

from stats.models import Game


def final_score_hash(game: Game) -> str | None:
    """Return a hash of the final score, or None if the game has no final score.

    A game is final when it is completed, not cancelled and both scores are
    present. A cancelled game, or one marked completed without scores, has no
    result to grade.
    """
    if (
        not game.completed
        or game.cancelled
        or game.home_points is None
        or game.away_points is None
    ):
        return None
    payload = f"{game.home_points}-{game.away_points}"
    return hashlib.sha256(payload.encode()).hexdigest()
