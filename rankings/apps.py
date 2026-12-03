"""App configuration for the rankings app."""

from django.apps import AppConfig


class RankingsConfig(AppConfig):
    """Registers the rankings app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "rankings"
    verbose_name = "Rankings"
