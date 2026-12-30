"""App configuration for the core app."""

import logging
from typing import override

from django.apps import AppConfig
from django.conf import settings
from django.tasks.signals import task_finished, task_started

from config.error_reporting import init_error_reporting
from core.services.task_logging import log_task_finished, log_task_started

logger = logging.getLogger(__name__)


class CoreConfig(AppConfig):
    """Registers the core app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Core"

    @override
    def ready(self) -> None:
        """Start error reporting if enabled, and connect the signal handlers."""
        # Every role (web, worker, scheduler, commands) loads this app, so one
        # call here covers them all. A no-op unless SENTRY_DSN is set.
        init_error_reporting(
            settings.SENTRY_DSN,
            release=settings.APP_VERSION,
            environment="development" if settings.DEBUG else "production",
        )
        if settings.LOG_SQL_REQUESTED and not settings.LOG_SQL:
            logger.warning(
                "LOG_SQL is ignored outside the development settings, "
                "because queries can contain personal data."
            )
        # Imported here because the service imports models, which need loaded apps.
        from core.services.runtime_settings import connect_signals

        connect_signals()
        task_started.connect(log_task_started, dispatch_uid="core.log_task_started")
        task_finished.connect(log_task_finished, dispatch_uid="core.log_task_finished")
        # Only development and test settings install zeal; production never
        # imports it.
        if "zeal" in settings.INSTALLED_APPS:
            from core.services.task_n_plus_one import connect_task_signals

            connect_task_signals()
