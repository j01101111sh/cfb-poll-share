"""Synthetic per-game efficiency counts for the dev seed, with zero CFBD calls.

The recorded sample has no ``/game/box/advanced`` responses and the demo games
only get box scores, so the counts the optional ``game_advanced`` sync stores
(docs/game-efficiency.md) would be empty in a fresh dev stack. This writes three
of them (plays, successful plays, total PPA) for every completed game.

The numbers are deterministic (derived from primary keys) so a team ranks in a
stable order, and a game that already has any of the three counts is left alone.
That keeps real synced counts safe and makes a second run change nothing.
"""

import logging

from stats.models import Game, StatDefinition, TeamGameStat
from stats.services.seed_stat_definitions import seed_stat_definitions

logger = logging.getLogger(__name__)

PLAYS_KEY = "team.off_plays"
SUCCESSFUL_KEY = "team.off_successful_plays"
PPA_KEY = "team.off_total_ppa"
KEYS = (PLAYS_KEY, SUCCESSFUL_KEY, PPA_KEY)


def seed_game_efficiency() -> int:
    """Write the three counts for completed games that have none; return rows written."""
    seed_stat_definitions()
    definitions = {d.key: d for d in StatDefinition.objects.filter(key__in=KEYS)}
    already = set(
        TeamGameStat.objects.filter(stat_definition__key__in=KEYS).values_list(
            "game_id", flat=True
        )
    )
    games = (
        Game.objects.filter(completed=True)
        .exclude(pk__in=already)
        .select_related("home_team_season", "away_team_season")
    )
    rows: list[TeamGameStat] = []
    for game in games:
        for team_season in (game.home_team_season, game.away_team_season):
            plays = 60.0 + game.pk % 7
            successful = round(plays * (0.35 + 0.05 * (team_season.pk % 5)))
            values = {
                PLAYS_KEY: plays,
                SUCCESSFUL_KEY: float(successful),
                PPA_KEY: plays * (0.05 * (team_season.pk % 5)),
            }
            rows.extend(
                TeamGameStat(
                    game=game,
                    team_season=team_season,
                    stat_definition=definitions[key],
                    value=value,
                )
                for key, value in values.items()
            )
    TeamGameStat.objects.bulk_create(rows, batch_size=1000)
    logger.info("Seeded %d synthetic efficiency rows", len(rows))
    return len(rows)
