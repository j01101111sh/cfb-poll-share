"""App configuration for the rankings app."""

from typing import override

from django.apps import AppConfig


class RankingsConfig(AppConfig):
    """Registers the rankings app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "rankings"
    verbose_name = "Rankings"

    @override
    def ready(self) -> None:
        """Connect the signal receivers."""
        from rankings import signals  # noqa: F401  # registers receivers
