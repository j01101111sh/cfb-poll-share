"""Turn a derived team stat's expression into SQL, so it can be ranked.

``derived_team_stats.EXPRESSIONS`` is the one definition of each derived stat.
This module builds the same arithmetic as a database expression over scalar
subqueries of ``TeamSeasonStat`` (and, for ``game.*`` inputs, of ``Game``), with the same rules as the Python version:
the result is NULL when an input is missing or a divisor is zero.
"""

from django.db.models import Expression, F, FloatField, OuterRef, Subquery, Value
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


def is_rankable(key: str) -> bool:
    """Return whether ``key`` is a derived stat with a SQL expression."""
    return key in EXPRESSIONS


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


def derived_value(key: str, team_season: str = "pk") -> Expression | F:
    """Return the SQL expression for derived stat ``key``.

    ``team_season`` is the lookup, on the rows it is annotated onto, of the
    ``TeamSeason`` id (``pk`` when annotating ``TeamSeason`` itself).
    """
    return _to_sql(EXPRESSIONS[key], team_season)
