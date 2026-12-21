"""Add per-game efficiency counts to the sample season, for ``manage.py shell``.

The sample has box scores but no efficiency counts, which the optional
``game_advanced`` sync stores (docs/game-efficiency.md). This writes the rows
that sync would have written for every completed game, directly, so there are no
CFBD calls and the feature flag is not needed. The logic is the dev seed's
(``stats.services.seed_game_efficiency``); the e2e stack seeds with
``--no-efficiency`` so the test sees the before state. Safe to run twice: games
that have counts are skipped. Prints ``seeded <n>``. Settings: the development
ones (the same as the seed command).
"""

from stats.services.seed_game_efficiency import seed_game_efficiency

print(f"seeded {seed_game_efficiency()}")  # noqa: T201  # the caller reads this line
