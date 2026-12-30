"""A saved ranking recipe: which stats, what weights and which cohort."""

import secrets
from decimal import Decimal
from typing import TYPE_CHECKING, override

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from stats.services.opponent_adjusted_options import (
    MAX_RIDGE_GAMES,
    MIN_RIDGE_GAMES,
    RIDGE_GAMES,
    AdjustOptions,
)

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from rankings.models.consensus_source import ConsensusSource
    from rankings.models.manual_ranking_entry import ManualRankingEntry
    from rankings.models.points_rule import PointsRule
    from rankings.models.ranking_component import RankingComponent
    from rankings.models.ranking_stage import RankingStage
    from rankings.services.scoring import ScoringComponent

from stats.models import SeasonType

# The latest week number CFBD uses within one season type.
MAX_WEEK = 20

# Longest formula; the parser enforces the same limit (rankings.services.formula).
MAX_FORMULA_LENGTH = 500

# Most games a last-N window may hold (a season has at most 15 or so games).
MAX_LAST_N_GAMES = 20
# Most games a decaying prior-season weight may take to fall to zero.
MAX_PRIOR_DECAY_GAMES = 15
# Longest half-life, in weeks, of the in-season recency weighting.
MAX_RECENCY_HALF_LIFE_WEEKS = 20

# ``token_urlsafe(9)`` yields 12 URL-safe characters (72 bits of randomness).
SLUG_BYTES = 9


def new_slug() -> str:
    """Return an unguessable slug for a share link."""
    return secrets.token_urlsafe(SLUG_BYTES)


class Cohort(models.TextChoices):
    """Which teams a ranking ranks."""

    FBS = "fbs", "FBS"
    FBS_FCS = "fbs_fcs", "FBS and FCS"
    CONFERENCE = "conference", "One conference"


class Normalization(models.TextChoices):
    """How each stat is put on a common scale before weighting."""

    ZSCORE = "zscore", "Z-score"
    PERCENTILE = "percentile", "Percentile"


class MissingPolicy(models.TextChoices):
    """What to do with a team that has no value for a stat."""

    EXCLUDE = "exclude", "Leave the team out"
    AVERAGE = "average", "Score it as average"
    WORST = "worst", "Score it as the worst in the cohort"


class PriorMode(models.TextChoices):
    """How much of the previous season a ranking blends in (docs/prior-season-blend.md)."""

    OFF = "off", "Current season only"
    FULL = "full", "Prior season counts as much as the current one"
    FIXED = "fixed", "Fixed prior weight"
    DECAYING = "decaying", "Prior weight fades as games are played"


class Visibility(models.TextChoices):
    """Who can open a ranking."""

    INSTANCE_PUBLIC = "instance_public", "Everyone on this instance"
    LINK_ONLY = "link_only", "Only people with the link"


class Mode(models.TextChoices):
    """How a ranking's order is decided."""

    FORMULA = "formula", "Formula"
    MANUAL = "manual", "Hand-ordered"
    POINTS = "points", "Game points"
    STAGED = "staged", "Multi-step"


class Aggregation(models.TextChoices):
    """How a game-points ranking turns a team's game points into one score."""

    PER_GAME = "per_game", "Average per game"
    TOTAL = "total", "Total"


class StagePass(models.TextChoices):
    """What one stage hands to the next in a multi-step ranking."""

    SCORE = "score", "Normalized score"
    RANK = "rank", "Rank"


class CombineMethod(models.TextChoices):
    """How a consensus ranking merges its sources (docs/consensus-rankings.md)."""

    AVERAGE_RANK = "average_rank", "Average rank"
    BORDA = "borda", "Borda points"
    NORMALIZED = "normalized", "Average of normalized scores"


class UnrankedRule(models.TextChoices):
    """What a consensus ranking does with a team a source does not list."""

    PLACEHOLDER = "placeholder", "Count it as ranked just below the source's list"
    LISTED_ONLY = "listed_only", "Score it only over the sources that list it"


# Fields below pass ``list(X.choices)`` for the reason given in stat_definition.py.


class RankingConfig(models.Model):
    """One saved ranking recipe.

    The scoring itself lives in ``rankings.services`` (E7-02). This row holds
    the options and, through ``RankingComponent``, the weighted stats.
    ``config_hash`` identifies the recipe's result: it changes whenever an option
    or component that could change the ranking changes, and is not affected by
    title, visibility or timestamps.
    """

    # Kept null if the owner is deleted so shared links keep working (ADR 0005).
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ranking_configs",
    )
    title = models.CharField(max_length=120)
    slug = models.SlugField(
        max_length=16, unique=True, default=new_slug, editable=False
    )
    season = models.ForeignKey(
        "stats.Season",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ranking_configs",
        help_text="Blank means whichever season is current.",
    )
    cohort = models.CharField(
        max_length=12, choices=list(Cohort.choices), default=Cohort.FBS
    )
    conference = models.ForeignKey(
        "stats.Conference",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ranking_configs",
        help_text="Required when the cohort is one conference.",
    )
    normalization = models.CharField(
        max_length=12,
        choices=list(Normalization.choices),
        default=Normalization.ZSCORE,
    )
    missing_policy = models.CharField(
        max_length=10,
        choices=list(MissingPolicy.choices),
        default=MissingPolicy.EXCLUDE,
    )
    # Weighted and formula rankings only: blend in the previous season's stats.
    prior_mode = models.CharField(
        max_length=8,
        choices=list(PriorMode.choices),
        default=PriorMode.OFF,
        help_text="Blend in last season's stats. Useful early in a season, when "
        "few games have been played.",
    )
    prior_weight = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        default=Decimal("0.50"),
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(1)],
        help_text="How much one game of last season counts next to one game of "
        "this season (0.30 means 30%). For a fading weight, where it starts.",
    )
    prior_decay_games = models.PositiveSmallIntegerField(
        default=6,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_PRIOR_DECAY_GAMES)],
        help_text="A fading prior weight reaches zero once a team has played "
        "this many games.",
    )
    # Weighted and formula rankings only: weight recent games more heavily.
    recency_half_life_weeks = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[
            MinValueValidator(1),
            MaxValueValidator(MAX_RECENCY_HALF_LIFE_WEEKS),
        ],
        help_text="Weight recent games more heavily: a game this many weeks old "
        "counts half as much as one played today. Leave blank to count every "
        "game of the season equally.",
    )
    # Weighted, formula and multi-step rankings only: how the opponent-adjusted
    # stats are solved (ADR 0017). Blank and off are the leaderboard defaults.
    adjust_penalty = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal(str(MIN_RIDGE_GAMES))),
            MaxValueValidator(Decimal(str(MAX_RIDGE_GAMES))),
        ],
        help_text="How strongly a team with few games is pulled toward average, "
        "from 0.5 to 20 games. Leave blank for the standard 4.",
    )
    adjust_home_field = models.BooleanField(
        default=False,
        help_text="Allow for home-field advantage, fitted from the season's games.",
    )
    # Weighted, formula and multi-step rankings only: limit which games feed the
    # stats (docs/game-filters.md).
    fbs_opponents_only = models.BooleanField(
        default=False,
        help_text="Count only games against FBS opponents, to leave out FCS padding.",
    )
    last_n_games = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_LAST_N_GAMES)],
        help_text="Use only each team's most recent games. Blank uses every game.",
    )
    last_n_reach_back = models.BooleanField(
        default=False,
        help_text="A team with fewer games than this in the current season also "
        "uses its latest games from last season to make up the number.",
    )
    visibility = models.CharField(
        max_length=16,
        choices=list(Visibility.choices),
        default=Visibility.LINK_ONLY,
    )
    # A ranking is created in one mode and keeps it (docs/manual-rankings.md).
    mode = models.CharField(
        max_length=8, choices=list(Mode.choices), default=Mode.FORMULA, editable=False
    )
    # Manual rankings only: the poll week the hand-made order is for.
    week_season_type = models.CharField(
        max_length=12,
        choices=list(SeasonType.choices),
        default=SeasonType.REGULAR,
        blank=True,
    )
    week = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_WEEK)],
        help_text="The week this order is for. Used by hand-ordered rankings only.",
    )
    # Algebraic rankings only: the formula text. Blank means a weighted sum of
    # components. A ranking has one or the other, never both.
    formula = models.CharField(
        max_length=MAX_FORMULA_LENGTH,
        blank=True,
        help_text="An algebraic formula over stats. Leave the stats list empty when you use one.",
    )
    forked_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forks",
    )
    # Human-assisted rankings only: the ranking this one was adjusted from, and
    # how many places the owner may move a team from its computed rank.
    adjusted_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="adjustments",
        editable=False,
    )
    max_move = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Most places a team may move from its computed rank. Blank means no limit.",
    )
    # Game-points rankings only: sum the points or average them per game played.
    aggregation = models.CharField(
        max_length=8,
        choices=list(Aggregation.choices),
        default=Aggregation.PER_GAME,
        help_text="Game-points rankings only. An average is fair when teams have "
        "played different numbers of games.",
    )
    # Multi-step rankings only: whether a combining stage reads its inputs'
    # standardized scores or their ranks (docs/multi-step-rankings.md).
    stage_pass = models.CharField(
        max_length=5,
        choices=list(StagePass.choices),
        default=StagePass.SCORE,
        help_text="Multi-step rankings only. Scores keep how far apart teams are; "
        "ranks ignore it.",
    )
    # Consensus rankings only: how the sources are merged ("" for every other
    # ranking) and what happens to a team a source leaves out.
    combine_method = models.CharField(
        max_length=12,
        choices=[("", "Not a consensus ranking"), *CombineMethod.choices],
        blank=True,
        default="",
    )
    unranked_rule = models.CharField(
        max_length=12,
        choices=list(UnrankedRule.choices),
        default=UnrankedRule.PLACEHOLDER,
    )
    hidden_by_staff = models.BooleanField(
        default=False,
        help_text="Set by staff to take a ranking off every list and link.",
    )
    config_hash = models.CharField(max_length=64, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Reverse side of ``RankingComponent.config``, declared for the type checker.
    components: RelatedManager[RankingComponent]
    manual_entries: RelatedManager[ManualRankingEntry]
    points_rules: RelatedManager[PointsRule]
    stages: RelatedManager[RankingStage]
    consensus_sources: RelatedManager[ConsensusSource]
    forks: RelatedManager[RankingConfig]
    adjustments: RelatedManager[RankingConfig]

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("-updated_at",)
        constraints = (
            models.CheckConstraint(
                condition=Q(cohort="conference", conference__isnull=False)
                | ~Q(cohort="conference") & Q(conference__isnull=True),
                name="ranking_config_conference_iff_cohort",
            ),
            models.CheckConstraint(
                condition=~Q(mode="manual") | Q(week__isnull=False),
                name="ranking_config_manual_has_week",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the title."""
        return str(self.title)

    @override
    def save(self, *args: object, **kwargs: object) -> None:
        """Refresh ``config_hash`` so it always matches the saved options."""
        # Imported here: the service imports this module for the choice classes.
        from rankings.services.config_hash import compute_config_hash

        self.config_hash = compute_config_hash(self)
        super().save(*args, **kwargs)  # ty: ignore[invalid-argument-type]  # forwarded as received

    @property
    def has_recency(self) -> bool:
        """Return whether recent games of this season count for more."""
        return self.recency_half_life_weeks is not None

    @property
    def adjust_options(self) -> AdjustOptions:
        """Return how this ranking's opponent-adjusted stats are solved."""
        penalty = self.adjust_penalty
        return AdjustOptions(
            ridge=RIDGE_GAMES if penalty is None else float(penalty),
            home_field=self.adjust_home_field,
        )

    @property
    def adjust_summary(self) -> str:
        """Return the non-default adjustment options in words, or blank."""
        options = self.adjust_options
        words = []
        if options.ridge != RIDGE_GAMES:
            words.append(f"penalty {options.ridge:g} games")
        if options.home_field:
            words.append("home-field term on")
        return ", ".join(words)

    @property
    def has_prior(self) -> bool:
        """Return whether the previous season is blended into the stats."""
        return self.prior_mode != PriorMode.OFF

    # Set only on an unsaved draft (rankings.services.draft): the stat rows a
    # backtest scores in place of saved components. Not a database field.
    draft_components: tuple[ScoringComponent, ...] | None = None

    @property
    def has_game_filter(self) -> bool:
        """Return True if the FBS-only or last-N option is on."""
        return self.fbs_opponents_only or self.last_n_games is not None

    @property
    def needs_game_level(self) -> bool:
        """Return True if the stats must be summed from box scores, game by game.

        Season stats are latest-value snapshots, so a game filter or recency
        weighting cannot be applied to them (docs/game-filters.md,
        docs/recency-weighting.md).
        """
        return self.has_game_filter or self.has_recency

    @property
    def is_manual(self) -> bool:
        """Return whether the order is set by hand rather than by a formula."""
        return self.mode == Mode.MANUAL

    @property
    def is_points(self) -> bool:
        """Return whether teams are ranked by points earned in each game."""
        return self.mode == Mode.POINTS

    @property
    def is_staged(self) -> bool:
        """Return whether the ranking is built from named stages feeding one another."""
        return self.mode == Mode.STAGED

    @property
    def is_algebraic(self) -> bool:
        """Return whether the score is a formula rather than a weighted sum of stats."""
        return bool(self.formula)

    @property
    def is_adjusted(self) -> bool:
        """Return whether this is a hand-adjusted copy of another ranking's order."""
        return self.adjusted_from_id is not None

    @property
    def is_consensus(self) -> bool:
        """Return whether this ranking merges other rankings, polls and ratings."""
        return bool(self.combine_method)

    @property
    def editor_route(self) -> str:
        """Return the URL name of the page that edits this ranking."""
        if self.is_adjusted:
            return "rankings:adjust"
        if self.is_consensus:
            return "rankings:edit_consensus"
        if self.is_points:
            return "rankings:edit_points"
        if self.is_staged:
            return "rankings:edit_stages"
        return "rankings:edit_manual" if self.is_manual else "rankings:edit"

    @property
    def week_key(self) -> str:
        """Return the poll week key (``regular-5``), or ``""`` for a formula ranking."""
        return f"{self.week_season_type}-{self.week}" if self.week is not None else ""

    @override
    def clean(self) -> None:
        """Explain the cohort, conference and week rules before the database does."""
        super().clean()
        if self.is_manual and self.week is None:
            raise ValidationError({"week": "Choose the week this order is for."})
        if self.cohort == Cohort.CONFERENCE and self.conference_id is None:
            raise ValidationError({"conference": "Choose a conference."})
        if self.cohort != Cohort.CONFERENCE and self.conference_id is not None:
            raise ValidationError(
                {"conference": "Leave blank unless the cohort is one conference."}
            )
        # ``full`` always weighs a prior game as one game, so only the others read
        # the weight.
        if (
            self.prior_mode in (PriorMode.FIXED, PriorMode.DECAYING)
            and not Decimal("0.01") <= self.prior_weight <= 1
        ):
            raise ValidationError({"prior_weight": "Use a weight from 0.01 to 1."})
        if self.recency_half_life_weeks is not None and not (
            1 <= self.recency_half_life_weeks <= MAX_RECENCY_HALF_LIFE_WEEKS
        ):
            raise ValidationError(
                {
                    "recency_half_life_weeks": "Use from 1 to "
                    f"{MAX_RECENCY_HALF_LIFE_WEEKS} weeks."
                }
            )
        if self.prior_mode == PriorMode.DECAYING and not (
            1 <= self.prior_decay_games <= MAX_PRIOR_DECAY_GAMES
        ):
            raise ValidationError(
                {"prior_decay_games": f"Use from 1 to {MAX_PRIOR_DECAY_GAMES} games."}
            )
        if self.last_n_reach_back and self.last_n_games is None:
            raise ValidationError(
                {"last_n_reach_back": "Choose how many games to use first."}
            )
        if self.last_n_games is not None and self.has_prior:
            # Both pull in last season's games; using both would count a game twice.
            raise ValidationError(
                {
                    "last_n_games": "Last N games cannot be combined with prior-year stats."
                }
            )
        if self.has_game_filter and (
            self.is_manual or self.is_points or self.is_consensus
        ):
            raise ValidationError(
                "FBS-only and last-N apply to weighted, formula and multi-step rankings."
            )
