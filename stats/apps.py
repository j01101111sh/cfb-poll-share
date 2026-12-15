"""App configuration for the stats app."""

from typing import override

from django.apps import AppConfig


class StatsConfig(AppConfig):
    """Registers the stats app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "stats"
    verbose_name = "Stats"

    @override
    def ready(self) -> None:
        """Register the resource syncs and the signal receivers."""
        from stats import receivers  # noqa: F401  # registers receivers

        # Imported for its side effect: each module registers its resource.
        from stats.services import (
            sync_game_advanced,  # noqa: F401  # registers GAME_ADVANCED
            sync_game_stats,  # noqa: F401  # registers GAME_STATS
            sync_games,  # noqa: F401  # registers GAMES
            sync_lines,  # noqa: F401  # registers LINES
            sync_player_season_stats,  # noqa: F401  # registers stats
            sync_players,  # noqa: F401  # registers PLAYERS
            sync_polls,  # noqa: F401  # registers POLLS
            sync_ratings,  # noqa: F401  # registers RATINGS
            sync_team_season_stats,  # noqa: F401  # registers stats
            sync_teams,  # noqa: F401  # registers TEAMS
        )
