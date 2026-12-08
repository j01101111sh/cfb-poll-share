"""An append-only record of what happened to a predictive model."""

from typing import Any, override

from django.db import models
from django.db.models import QuerySet
from django.utils import timezone

from predictions.exceptions import AuditLogImmutableError
from predictions.models.pick import Pick
from predictions.models.predictive_model import PredictiveModel
from stats.models import Game


class AuditEventKind(models.TextChoices):
    """What happened."""

    CLASSIFIED = "classified", "Made predictive"
    FORKED = "forked", "Forked from an earlier version"
    LOCKED = "locked", "Locked"
    MISSED_LOCK = "missed_lock", "Missed a lock"
    PICK_VOIDED = "pick_voided", "Pick voided"
    RELOCKED = "relocked", "Game locked again"
    REGRADED = "regraded", "Re-graded after a score change"


class ModelAuditEventQuerySet(QuerySet["ModelAuditEvent"]):
    """A queryset that refuses bulk changes, so the log stays append-only."""

    @override
    def update(self, **kwargs: Any) -> int:
        """Refuse: audit events are never changed."""
        raise AuditLogImmutableError("Audit events cannot be changed")

    @override
    def delete(self) -> tuple[int, dict[str, int]]:
        """Refuse: audit events are never deleted."""
        raise AuditLogImmutableError("Audit events cannot be deleted")


class ModelAuditEvent(models.Model):
    """One thing that happened to a model, kept so its record can be checked.

    Rows are only ever added. ``save()`` refuses to change a saved row,
    ``delete()`` and bulk ``update()``/``delete()`` refuse, the admin is
    read-only, and a PostgreSQL trigger (migration 0010) rejects any ``UPDATE``
    or ``DELETE``. ``occurred_at`` is when the event was written.
    ``actor_user_id`` is a plain number, not a foreign key, so deleting a user
    never rewrites a row.
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.PROTECT, related_name="audit_events"
    )
    kind = models.CharField(max_length=16, choices=list(AuditEventKind.choices))
    game = models.ForeignKey(
        Game, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    pick = models.ForeignKey(
        Pick, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    related_model = models.ForeignKey(
        PredictiveModel,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The other model, for a fork (the parent).",
    )
    actor_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, editable=False)

    objects = ModelAuditEventQuerySet.as_manager()  # ty: ignore[unsound-assignment]  # stubs type as_manager() as a plain Manager

    class Meta:
        """Oldest first, so the log reads as a history."""

        ordering = ("occurred_at", "id")
        indexes = (models.Index(fields=("model", "kind"), name="audit_model_kind"),)

    @override
    def __str__(self) -> str:
        """Return the model and what happened."""
        return f"model {self.model_id}: {self.kind}"

    @override
    def save(self, *args: Any, **kwargs: Any) -> None:
        """Insert a new row; refuse to change a saved one."""
        if not self._state.adding:
            raise AuditLogImmutableError("Audit events cannot be changed")
        super().save(*args, **kwargs)

    @override
    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        """Refuse: audit events are never deleted."""
        raise AuditLogImmutableError("Audit events cannot be deleted")
