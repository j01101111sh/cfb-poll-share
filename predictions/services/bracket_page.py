"""Everything a bracket page needs beyond the bracket itself: the real bracket and baselines."""

import logging
from dataclasses import dataclass

from predictions.models import PlayoffField
from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_grading import (
    BracketGrade,
    chalk_picks,
    grade_picks,
    vegas_picks,
)
from predictions.services.bracket_real import RealSlot, field_seeds, real_bracket

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FieldStanding:
    """The real bracket and the two baselines, graded once for a whole page."""

    real: dict[str, RealSlot]
    chalk: BracketGrade
    vegas: BracketGrade


def field_standing(
    field: PlayoffField, fmt: BracketFormat, seeds: dict[int, int] | None = None
) -> FieldStanding:
    """Return the real bracket and both baselines for ``field``.

    ``seeds`` is the field a bracket was made from (the committee-seed baseline
    follows it); it defaults to the live field.
    """
    real = real_bracket(field, fmt)
    return FieldStanding(
        real=real,
        chalk=grade_picks(fmt, chalk_picks(fmt, seeds or field_seeds(field)), real),
        vegas=grade_picks(fmt, vegas_picks(fmt, real), real),
    )
