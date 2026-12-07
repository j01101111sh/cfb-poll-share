"""Which games a predictive model tracks."""

from datetime import datetime

from predictions.models import PredictiveModel


def tracks_game(model: PredictiveModel, kickoff: datetime) -> bool:
    """Return whether ``model`` may make a pick for a game kicking off at ``kickoff``.

    A model starts at the next unlocked game: only games that kick off after
    it was created count, so nothing is back-filled into forward results.
    Retired models track nothing new.
    """
    if model.retired_at is not None:
        return False
    return kickoff > model.created_at
