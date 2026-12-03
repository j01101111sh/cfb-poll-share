"""App configuration for the accounts app."""

from typing import override

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Registers the accounts app with Django."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
    verbose_name = "Accounts"

    @override
    def ready(self) -> None:
        """Connect the sign-in audit log."""
        from accounts.services.audit_log import connect_audit_signals

        connect_audit_signals()
