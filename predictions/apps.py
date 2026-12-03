"""App configuration for the predictions app."""

from django.apps import AppConfig


class PredictionsConfig(AppConfig):
    """Registers the predictions app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "predictions"
    verbose_name = "Predictions"
