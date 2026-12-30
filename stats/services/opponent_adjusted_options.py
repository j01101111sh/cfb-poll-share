"""The choices a ranking can make about the opponent adjustment (ADR 0017).

Kept apart from the solver, which reads the database, so models can import it.
"""

from dataclasses import dataclass
from typing import Final

# Pseudo-games of average performance added to every team's offense and defense,
# unless a ranking chooses its own, within these bounds.
RIDGE_GAMES: Final = 4.0
MIN_RIDGE_GAMES: Final = 0.5
MAX_RIDGE_GAMES: Final = 20.0


@dataclass(frozen=True, slots=True)
class AdjustOptions:
    """How the model is solved; the defaults are what leaderboards always use."""

    ridge: float = RIDGE_GAMES
    home_field: bool = False


DEFAULT_OPTIONS: Final = AdjustOptions()
