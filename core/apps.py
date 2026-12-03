"""App configuration for the core app."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Registers the core app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Core"
