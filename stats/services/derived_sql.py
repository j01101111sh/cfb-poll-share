"""Turn a derived team stat's expression into SQL, so it can be ranked.

``derived_team_stats.EXPRESSIONS`` is the one definition of each derived stat.
This module builds the same arithmetic as a database expression over scalar
subqueries of ``TeamSeasonStat`` (and, for ``game.*`` inputs, of ``Game``), with the same rules as the Python version:
the result is NULL when an input is missing or a divisor is zero.
"""

from django.db.models import (
    Case,
    Expression,
    F,
    FloatField,
    OuterRef,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import NullIf

from stats.models import TeamSeasonStat
from stats.services.derived_team_stats import (
    EXPRESSIONS,
    Diff,
    Expr,
    Ratio,
    Stored,
    Sum,
)
from stats.services.game_totals import GAME_KEYS, game_total_subquery
from stats.services.strength_of_record import SOR_KEY, strength_of_record


def is_rankable(key: str) -> bool:
    """Return whether ``key`` is a derived stat the database can rank."""
    return key in EXPRESSIONS or key == SOR_KEY


def _to_sql(expr: Expr, team_season: str) -> Expression | F:
    """Build the database expression; ``team_season`` is the outer row's path."""
    match expr:
        case Stored(key) if key in GAME_KEYS:
            return game_total_subquery(key, team_season)
        case Stored(key):
            return Subquery(
                TeamSeasonStat.objects.filter(
                    team_season=OuterRef(team_season), stat_definition__key=key
                ).values("value")[:1],
                output_field=FloatField(),
            )
        case Sum(left, right):
            return _to_sql(left, team_season) + _to_sql(right, team_season)
        case Diff(left, right):
            return _to_sql(left, team_season) - _to_sql(right, team_season)
        case Ratio(numerator, denominator):
            return _to_sql(numerator, team_season) / NullIf(
                _to_sql(denominator, team_season), Value(0.0)
            )


def derived_value(
    key: str, team_season: str = "pk", season: int | None = None
) -> Expression | F:
    """Return the SQL expression for derived stat ``key``.

    Strength of record is worked out in Python for ``season`` (it needs every
    team's rating) and handed to the database as constants, NULL elsewhere.

    ``team_season`` is the lookup, on the rows it is annotated onto, of the
    ``TeamSeason`` id (``pk`` when annotating ``TeamSeason`` itself).
    """
    if key == SOR_KEY:
        if season is None:
            raise ValueError("Strength of record needs a season.")
        return Case(
            *(
                When(**{team_season: team, "then": Value(value)})
                for team, value in strength_of_record(season).items()
            ),
            default=Value(None),
            output_field=FloatField(),
        )
    return _to_sql(EXPRESSIONS[key], team_season)
