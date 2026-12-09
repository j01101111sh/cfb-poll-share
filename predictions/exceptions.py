"""Errors raised by the predictions app."""

from django.core.exceptions import ValidationError


class ModelLockedError(ValidationError):
    """A locked predictive model's recipe or parameters cannot change.

    Fork a new version instead. It is a ``ValidationError`` so views can show
    its message like any other form problem.
    """

    def __init__(self, fields: list[str]) -> None:
        """Remember which locked ``fields`` the caller tried to change."""
        self.fields = fields
        super().__init__(
            "This model is locked, so its "
            + ", ".join(sorted(fields))
            + " cannot change. Fork a new version instead.",
            code="model_locked",
        )


class AuditLogImmutableError(RuntimeError):
    """The model audit log is append-only: nothing in it can change or go."""


class BracketError(ValidationError):
    """A bracket or its field cannot be made or changed as asked.

    A ``ValidationError`` so views can show its message like a form problem.
    """
