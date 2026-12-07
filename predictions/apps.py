"""App configuration for the predictions app."""

from typing import override

from django.apps import AppConfig


class PredictionsConfig(AppConfig):
    """Registers the predictions app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "predictions"
    verbose_name = "Predictions"

    @override
    def ready(self) -> None:
        """Register the signal receivers."""
        from predictions import receivers  # noqa: F401  # registers receivers
