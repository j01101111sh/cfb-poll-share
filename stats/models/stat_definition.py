"""The metadata row that describes one stat everywhere it is shown or used."""

import re
from typing import override

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

# Keys read ``team.<name>`` or ``player.<name>``: stable, lowercase, and safe to
# use in URLs and query strings. A key is never reused for a different stat.
KEY_PATTERN = re.compile(r"^(team|player)\.[a-z][a-z0-9_]*$")

# The most decimal places any stat is shown with.
MAX_DECIMALS = 4

# Position codes a player stat can be limited to. An empty list means all.
PLAYER_POSITIONS: tuple[str, ...] = (
    "QB",
    "RB",
    "FB",
    "WR",
    "TE",
    "OL",
    "DL",
    "DE",
    "DT",
    "LB",
    "DB",
    "CB",
    "S",
    "K",
    "P",
    "LS",
    "ATH",
)


class StatEntity(models.TextChoices):
    """Who a stat is about."""

    TEAM = "team", "Team"
    PLAYER = "player", "Player"


class StatCategory(models.TextChoices):
    """The group a stat is listed under in pickers and leaderboards."""

    GENERAL = "general", "General"
    SCORING = "scoring", "Scoring"
    TOTAL_OFFENSE = "total_offense", "Total offense"
    PASSING = "passing", "Passing"
    RUSHING = "rushing", "Rushing"
    RECEIVING = "receiving", "Receiving"
    DEFENSE = "defense", "Defense"
    TURNOVERS = "turnovers", "Turnovers"
    SPECIAL_TEAMS = "special_teams", "Special teams"
    DISCIPLINE = "discipline", "Discipline"
    EFFICIENCY = "efficiency", "Efficiency"
    EXPLOSIVENESS = "explosiveness", "Explosiveness"
    HAVOC = "havoc", "Havoc"
    FIELD_POSITION = "field_position", "Field position"
    SITUATIONAL = "situational", "Situational"


class StatUnit(models.TextChoices):
    """How a stored value is read and formatted.

    ``percent`` values run from 0 to 100. ``fraction`` values run from 0 to 1
    and are shown as a percentage, and ``decimals`` counts the places of that
    percentage. ``ppa`` is predicted points added, in points per play.
    """

    COUNT = "count", "Count"
    YARDS = "yards", "Yards"
    POINTS = "points", "Points"
    PERCENT = "percent", "Percent (0 to 100)"
    FRACTION = "fraction", "Fraction (0 to 1, shown as a percentage)"
    PPA = "ppa", "Points added per play"
    SECONDS = "seconds", "Seconds"


class SampleBasis(models.TextChoices):
    """What a rate stat's minimum sample is counted in."""

    NONE = "none", "None"
    GAMES = "games", "Games"
    PLAYS = "plays", "Plays"
    PASS_ATTEMPTS = "pass_attempts", "Pass attempts"
    RUSH_ATTEMPTS = "rush_attempts", "Rushing attempts"
    RECEPTIONS = "receptions", "Receptions"
    FIELD_GOAL_ATTEMPTS = "field_goal_attempts", "Field goal attempts"
    PUNTS = "punts", "Punts"
    RETURNS = "returns", "Returns"


# Fields below pass ``list(X.choices)``: django-upgrade would rewrite a bare
# ``X.choices`` to ``X``, which the django-types stubs reject under ty.


class StatDefinition(models.Model):
    """One stat's label, unit, polarity and qualifier rules.

    This table drives labels, units, polarity and minimum samples everywhere
    (ADR 0005). Rows are seeded from ``stats/data/stat_definitions.json`` and
    are never deleted, because fact rows point at them. A stat that is no
    longer wanted is flagged ``deprecated`` instead.
    """

    key = models.CharField(
        max_length=64,
        unique=True,
        validators=[
            RegexValidator(
                KEY_PATTERN, "Use team.<name> or player.<name> in snake_case."
            )
        ],
        help_text="Stable identifier, such as team.off_ppa. Never reused.",
    )
    label = models.CharField(max_length=100)
    short_label = models.CharField(max_length=24, help_text="A compact column heading.")
    entity = models.CharField(max_length=10, choices=list(StatEntity.choices))
    category = models.CharField(max_length=20, choices=list(StatCategory.choices))
    unit = models.CharField(max_length=10, choices=list(StatUnit.choices))
    higher_is_better = models.BooleanField(
        help_text="False for stats where a lower value is better, such as turnovers."
    )
    source_endpoint = models.CharField(
        max_length=64,
        blank=True,
        help_text="CFBD endpoint the value comes from. Empty for derived stats.",
    )
    source_field = models.CharField(
        max_length=128,
        blank=True,
        help_text="Field in that endpoint's response. Empty for derived stats.",
    )
    decimals = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(MAX_DECIMALS)],
        help_text="Decimal places shown. For fractions, places of the percentage.",
    )
    sample_basis = models.CharField(
        max_length=20, choices=list(SampleBasis.choices), default=SampleBasis.NONE
    )
    default_qualifier_minimum = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Smallest sample, in sample_basis units, that a leaderboard "
        "ranks by default. Empty means no minimum.",
    )
    applicable_positions = models.JSONField(
        default=list,
        blank=True,
        help_text="List of position codes this player stat applies to. "
        "Empty means all.",
    )
    family = models.CharField(
        max_length=64,
        blank=True,
        help_text="Stats in one family measure nearly the same thing, so the "
        "ranking builder warns when they are combined.",
    )
    is_rate = models.BooleanField(
        default=False,
        help_text="True for averages and rates, which need a minimum sample.",
    )
    is_derived = models.BooleanField(
        default=False,
        help_text="True when the value is computed from stored facts, not synced.",
    )
    deprecated = models.BooleanField(
        default=False,
        help_text="Hidden from new rankings. Existing facts and rankings keep it.",
    )

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("entity", "category", "key")
        constraints = (
            models.CheckConstraint(
                condition=Q(entity="team", key__startswith="team.")
                | Q(entity="player", key__startswith="player."),
                name="stat_definition_key_matches_entity",
            ),
            models.CheckConstraint(
                condition=Q(decimals__lte=MAX_DECIMALS),
                name="stat_definition_decimals_max",
            ),
            models.CheckConstraint(
                condition=Q(default_qualifier_minimum__isnull=True)
                | ~Q(sample_basis="none"),
                name="stat_definition_minimum_needs_basis",
            ),
            models.CheckConstraint(
                condition=(
                    Q(is_derived=True, source_endpoint="", source_field="")
                    | Q(is_derived=False) & ~Q(source_endpoint="") & ~Q(source_field="")
                ),
                name="stat_definition_source_iff_synced",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the key."""
        return str(self.key)

    @override
    def clean(self) -> None:
        """Check the position list, which no database constraint covers."""
        super().clean()
        if not isinstance(self.applicable_positions, list) or not all(
            isinstance(position, str) for position in self.applicable_positions
        ):
            raise ValidationError(
                {"applicable_positions": "Must be a list of position codes."}
            )
        positions = [str(position) for position in self.applicable_positions]
        unknown = sorted(set(positions) - set(PLAYER_POSITIONS))
        if unknown:
            raise ValidationError(
                {"applicable_positions": f"Unknown positions: {', '.join(unknown)}."}
            )
        if positions and self.entity != StatEntity.PLAYER:
            raise ValidationError(
                {"applicable_positions": "Only player stats have positions."}
            )
