"""App configuration for the stats app."""

from django.apps import AppConfig


class StatsConfig(AppConfig):
    """Registers the stats app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "stats"
    verbose_name = "Stats"
