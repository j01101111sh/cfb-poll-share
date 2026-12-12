"""App configuration for the forum app."""

from django.apps import AppConfig


class ForumConfig(AppConfig):
    """Registers the forum app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "forum"
    verbose_name = "Forum"
