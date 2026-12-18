"""Synthetic box scores for a warehouse that has none (the recorded sample).

Models score teams from per-game stats, and the recorded sample has team season
totals and final scores only. Without a box score no model can score two teams
before a kickoff, so the demo models would make no picks at all. When the season
has no ``TeamGameStat`` rows, this writes one stat, ``team.rushing_yards``, for
both teams of every finished game: 100 yards plus 7 for each point scored. The
numbers are synthetic, like the rest of the sample. A snapshot with real box
scores is left alone. It is the same recipe as ``e2e/support/seed_box_scores_script.py``.
"""

import logging

from core.services.dev_community.demo_season import (
    DemoSeason,
    has_box_scores,
    played_games,
)
from stats.models import StatDefinition, TeamGameStat

logger = logging.getLogger(__name__)

SYNTHETIC_STAT = "team.rushing_yards"


def seed_box_scores(season: DemoSeason) -> int:
    """Write the synthetic box scores if the season has none; return rows written."""
    if has_box_scores(season):
        return 0
    stat = StatDefinition.objects.filter(key=SYNTHETIC_STAT).first()
    if stat is None:
        logger.warning("Stat %s is not defined; no box scores seeded", SYNTHETIC_STAT)
        return 0
    written = 0
    for game in played_games(season):
        if game.home_points is None or game.away_points is None:
            continue
        for team_season_id, points in (
            (game.home_team_season_id, game.home_points),
            (game.away_team_season_id, game.away_points),
        ):
            TeamGameStat.objects.update_or_create(
                game=game,
                team_season_id=team_season_id,
                stat_definition=stat,
                defaults={"value": 100 + 7 * points},
            )
            written += 1
    logger.info("Seeded %d synthetic box-score rows for %d", written, season.year)
    return written
