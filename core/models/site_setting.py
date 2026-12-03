"""Runtime settings an admin has saved in the database."""

from typing import override

from django.core.exceptions import ValidationError
from django.db import models

from config.runtime_settings import RUNTIME_SETTINGS_BY_KEY


class SiteSetting(models.Model):
    """One saved value of a runtime setting.

    Rows only matter while the setting's environment variable is unset; the
    resolver in ``core.services.runtime_settings`` applies that precedence.
    The value is stored as text and parsed by the setting's definition.
    """

    # Not a field with choices: a new runtime setting should not need a migration.
    key = models.CharField(max_length=64, unique=True)
    value = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Model options."""

        ordering = ("key",)

    @override
    def __str__(self) -> str:
        """Return the setting key."""
        return self.key

    @override
    def clean(self) -> None:
        """Reject unknown keys, secrets and values that the type cannot parse.

        Raises:
            ValidationError: If the key is a secret or the value is invalid.
        """
        super().clean()
        setting = RUNTIME_SETTINGS_BY_KEY.get(self.key)
        if setting is None:
            raise ValidationError({"key": f"{self.key} is not a runtime setting."})
        if setting.secret:
            raise ValidationError(
                {"key": f"{self.key} is a secret and is set with the environment."}
            )
        try:
            setting.parse(self.value)
        except ValueError as exc:
            raise ValidationError({"value": str(exc)}) from None
