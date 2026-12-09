"""The real playoff field for one season and format, entered by hand."""

from typing import override

from django.db import models

from stats.models import Season, TeamSeason


class PlayoffField(models.Model):
    """The teams in a season's playoff, with their seeds.

    An admin enters it by hand (Josh, 2026-12-08), so it is not derived from
    CFBD. ``lock_at`` is the first playoff kickoff, also entered by hand. Brackets
    can only be made before it, and the field cannot change from then on.
    """

    season = models.ForeignKey(
        Season, on_delete=models.PROTECT, related_name="playoff_fields"
    )
    format_slug = models.SlugField(max_length=30)
    lock_at = models.DateTimeField(
        help_text="The first playoff kickoff. Brackets lock before it."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """One field per season and format."""

        ordering = ("-season_id", "format_slug")
        constraints = (
            models.UniqueConstraint(
                fields=("season", "format_slug"), name="playoff_field_unique"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the season and format."""
        return f"{self.season_id} {self.format_slug}"


class PlayoffSeed(models.Model):
    """One seeded team in a ``PlayoffField``."""

    field = models.ForeignKey(
        PlayoffField, on_delete=models.CASCADE, related_name="seeds"
    )
    seed = models.PositiveSmallIntegerField()
    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        """A seed and a team each appear once per field."""

        ordering = ("field_id", "seed")
        constraints = (
            models.UniqueConstraint(
                fields=("field", "seed"), name="playoff_seed_unique_seed"
            ),
            models.UniqueConstraint(
                fields=("field", "team_season"), name="playoff_seed_unique_team"
            ),
            models.CheckConstraint(
                condition=models.Q(seed__gte=1), name="playoff_seed_positive"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the seed and team."""
        return f"{self.seed}. {self.team_season}"
