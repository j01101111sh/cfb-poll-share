"""App configuration for the core app."""

from typing import override

from django.apps import AppConfig
from django.tasks.signals import task_finished, task_started

from core.services.task_logging import log_task_finished, log_task_started


class CoreConfig(AppConfig):
    """Registers the core app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Core"

    @override
    def ready(self) -> None:
        """Connect the task logging and runtime settings cache handlers."""
        # Imported here because the service imports models, which need loaded apps.
        from core.services.runtime_settings import connect_signals

        connect_signals()
        task_started.connect(log_task_started, dispatch_uid="core.log_task_started")
        task_finished.connect(log_task_finished, dispatch_uid="core.log_task_finished")
