"""A predictive model: a frozen copy of a ranking recipe that makes picks."""

from collections.abc import Iterable
from typing import Any, override

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from predictions.exceptions import ModelLockedError
from rankings.models import Visibility

# Home-field advantage the form accepts, in points. Wide enough for any real
# estimate, narrow enough to catch a typo such as 25.
MIN_HFA = -10.0
MAX_HFA = 15.0

# Fields that freeze when ``first_locked_at`` is set. A PostgreSQL trigger
# (migration 0003) enforces the same list, so keep the two in step.
LOCKED_FIELDS = (
    "config_snapshot",
    "config_hash",
    "hfa_points",
    "k",
    "sigma",
    "params_fitted",
    "first_locked_at",
)


class PredictiveModel(models.Model):
    """One version of a predictive model.

    The recipe is copied from a ranking when the model is made and never reads
    the ranking again, so later edits to the ranking cannot change a live
    model (``config_snapshot`` and ``config_hash``). A model is named by its
    ``base_slug`` and ``version``; ``slug`` is ``<base_slug>-v<version>``.

    ``k`` and ``sigma`` are the margin parameters from ADR 0006. They stay null
    until the first pick run fits or defaults them (E8-04). They are then stored
    once and never refitted, with ``params_fitted`` saying which, so a forecast
    can be reproduced.

    A model tracks games from its creation on: it only ever predicts games
    that kick off after ``created_at`` (see ``services/tracking.py``), so
    nothing is back-filled into forward results.

    Once ``first_locked_at`` is set, the recipe, home-field advantage, ``k``
    and ``sigma`` are frozen (``LOCKED_FIELDS``): ``save()`` refuses to change
    them and so does a database trigger, which also stops ``update()``. Name,
    description and visibility stay editable. A changed recipe is a new
    version (``services/fork.py``).
    """

    # Kept null if the owner is deleted so the record of picks survives (ADR 0005).
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="predictive_models",
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    base_slug = models.SlugField(max_length=40)
    version = models.PositiveIntegerField(default=1)
    slug = models.SlugField(max_length=48, unique=True, editable=False)
    source_ranking = models.ForeignKey(
        "rankings.RankingConfig",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="predictive_models",
        help_text="The ranking this model was made from. Informational only.",
    )
    config_snapshot = models.JSONField(
        editable=False,
        help_text="The ranking recipe as it was when the model was made.",
    )
    config_hash = models.CharField(max_length=64, editable=False)
    hfa_points = models.FloatField(
        default=2.5, help_text="Home-field advantage in points of margin."
    )
    k = models.FloatField(
        null=True,
        blank=True,
        help_text="Points of margin per composite unit. Blank until fitted.",
    )
    sigma = models.FloatField(
        null=True,
        blank=True,
        help_text="Spread of forecast errors in points. Blank until fitted.",
    )
    params_fitted = models.BooleanField(
        null=True,
        blank=True,
        help_text="True if k and sigma were fitted, False if the defaults were used.",
    )
    visibility = models.CharField(
        max_length=16,
        choices=list(Visibility.choices),
        default=Visibility.LINK_ONLY,
    )
    first_locked_at = models.DateTimeField(null=True, blank=True, editable=False)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text="The version this one was forked from.",
    )
    comments_enabled = models.BooleanField(
        default=True,
        help_text="Whether signed-in members can comment. Not a locked field.",
    )
    retired_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("-created_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("base_slug", "version"), name="predictive_model_unique_version"
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1), name="predictive_model_version_positive"
            ),
            models.CheckConstraint(
                condition=Q(k__isnull=True) | Q(k__gt=0),
                name="predictive_model_k_positive",
            ),
            models.CheckConstraint(
                condition=Q(sigma__isnull=True) | Q(sigma__gt=0),
                name="predictive_model_sigma_positive",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the slug, for example ``my-model-v2``."""
        return str(self.slug)

    @override
    def save(self, *args: Any, **kwargs: Any) -> None:
        """Save, but refuse to change a locked model's frozen fields."""
        if not self._state.adding:
            self._reject_locked_changes(kwargs.get("update_fields"))
        super().save(*args, **kwargs)

    @override
    def clean(self) -> None:
        """Keep the home-field advantage within a believable range."""
        super().clean()
        if not MIN_HFA <= self.hfa_points <= MAX_HFA:
            raise ValidationError(
                {"hfa_points": f"Enter a value from {MIN_HFA:g} to {MAX_HFA:g} points."}
            )

    @property
    def is_locked(self) -> bool:
        """Return whether the model has been locked by its first pick."""
        return self.first_locked_at is not None

    def _reject_locked_changes(self, update_fields: Iterable[str] | None) -> None:
        """Raise ``ModelLockedError`` if the stored row is locked and differs.

        Compares against the database, not this instance, so a stale copy
        cannot slip a change through. Only the fields being saved count.
        """
        stored = (
            type(self)
            .objects.filter(pk=self.pk, first_locked_at__isnull=False)
            .values(*LOCKED_FIELDS)
            .first()
        )
        if stored is None:
            return
        saving = LOCKED_FIELDS if update_fields is None else update_fields
        changed = [
            field
            for field in LOCKED_FIELDS
            if field in saving and getattr(self, field) != stored[field]
        ]
        if changed:
            raise ModelLockedError(changed)
