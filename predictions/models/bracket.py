"""A model-picked bracket: every pick, locked in before the first kickoff."""

from typing import TYPE_CHECKING, Any, override

from django.conf import settings
from django.db import models
from django.db.models import Q

from predictions.models.playoff_field import PlayoffField
from predictions.models.predictive_model import PredictiveModel
from rankings.models import Visibility
from stats.models import TeamSeason

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


class Bracket(models.Model):
    """One version of a model's bracket for one playoff field.

    A bracket is created already locked: its picks are made all at once, from
    games kicked off before ``cutoff``, and ``locked_at`` is when they were
    written. Nothing but ``name`` and ``visibility`` changes afterwards, and a
    database trigger (migration 0011) enforces that. A rebuild, possible only
    before the field's ``lock_at``, is a new version with ``parent`` set.

    ``format_snapshot`` and ``seeds`` copy the format and the seeded field by
    value, so a later edit to either cannot rewrite what the bracket was
    asked to pick. ``k``, ``sigma`` and ``hfa_points`` are the model's margin
    numbers when the bracket locked.
    """

    # Kept null if the owner is deleted so the record survives (ADR 0005).
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="brackets",
    )
    model = models.ForeignKey(
        PredictiveModel, on_delete=models.PROTECT, related_name="brackets"
    )
    field = models.ForeignKey(
        PlayoffField, on_delete=models.PROTECT, related_name="brackets"
    )
    version = models.PositiveIntegerField(default=1)
    slug = models.SlugField(max_length=100, unique=True, editable=False)
    name = models.CharField(max_length=120)
    visibility = models.CharField(
        max_length=16,
        choices=list(Visibility.choices),
        default=Visibility.LINK_ONLY,
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text="The version this one was rebuilt from.",
    )
    format_snapshot = models.JSONField(editable=False)
    seeds = models.JSONField(
        editable=False,
        help_text="The seeded field when the bracket locked: seed to team season id.",
    )
    cutoff = models.DateTimeField(
        editable=False,
        help_text="Only games that kicked off before this fed the picks.",
    )
    k = models.FloatField(editable=False)
    sigma = models.FloatField(editable=False)
    hfa_points = models.FloatField(editable=False)
    locked_at = models.DateTimeField(editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    # Reverse side of ``BracketPick.bracket``, declared for the type checker.
    picks: RelatedManager[BracketPick]

    class Meta:
        """One row per version of a model's bracket for a field."""

        ordering = ("-locked_at", "-id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "field", "version"), name="bracket_unique_version"
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1), name="bracket_version_positive"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the slug."""
        return str(self.slug)

    @override
    def save(self, *args: Any, **kwargs: Any) -> None:
        """Save, but refuse to change a bracket's frozen fields once stored."""
        if not self._state.adding:
            allowed = {"name", "visibility"}
            fields = kwargs.get("update_fields")
            if fields is None or not set(fields) <= allowed:
                raise ValueError(
                    "A locked bracket can only change name and visibility."
                )
        super().save(*args, **kwargs)


class BracketPick(models.Model):
    """The model's pick for one game of the bracket.

    The matchup is stored by value (``home_team_season`` and
    ``away_team_season``), with the earlier slots that produced it
    (``home_from`` and ``away_from``, blank for a seed), so a later-round
    matchup can be traced back to the picks that led to it. "Home" is the better
    seed. ``points`` is what a correct pick is worth, copied from the format.
    Rows are only ever added.
    """

    bracket = models.ForeignKey(Bracket, on_delete=models.PROTECT, related_name="picks")
    slot = models.CharField(max_length=40)
    round = models.PositiveSmallIntegerField()
    home_team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="+"
    )
    away_team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="+"
    )
    home_seed = models.PositiveSmallIntegerField()
    away_seed = models.PositiveSmallIntegerField()
    home_from = models.CharField(max_length=40, blank=True)
    away_from = models.CharField(max_length=40, blank=True)
    picked_team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="+"
    )
    home_score = models.FloatField()
    away_score = models.FloatField()
    margin = models.FloatField()
    home_win_probability = models.FloatField()
    toss_up = models.BooleanField(default=False)
    hfa_applied = models.FloatField()
    points = models.PositiveSmallIntegerField()

    class Meta:
        """One pick per slot, and the pick is one of the two teams."""

        ordering = ("round", "id")
        constraints = (
            models.UniqueConstraint(
                fields=("bracket", "slot"), name="bracket_pick_unique_slot"
            ),
            models.CheckConstraint(
                condition=Q(picked_team_season=models.F("home_team_season"))
                | Q(picked_team_season=models.F("away_team_season")),
                name="bracket_pick_is_a_side",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the bracket and slot."""
        return f"{self.bracket_id} {self.slot}"

    @override
    def save(self, *args: Any, **kwargs: Any) -> None:
        """Save a new pick; refuse to change a stored one."""
        if not self._state.adding:
            raise ValueError("Bracket picks are never changed.")
        super().save(*args, **kwargs)
