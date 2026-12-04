"""Format a stat value for display, following its definition's unit and decimals."""

from stats.models import StatDefinition, StatUnit

MISSING = "—"

# Units whose values are shown with a percent sign.
_PERCENT_UNITS = {StatUnit.PERCENT, StatUnit.FRACTION}


def format_stat_value(definition: StatDefinition, value: float | None) -> str:
    """Return ``value`` as text, or an em dash when there is none.

    Fractions (0 to 1) are shown as percentages; ``decimals`` counts the places
    of the displayed number. Whole-number counts get thousands separators.
    """
    if value is None:
        return MISSING
    shown = value * 100 if definition.unit == StatUnit.FRACTION else value
    text = f"{shown:,.{definition.decimals}f}"
    return f"{text}%" if definition.unit in _PERCENT_UNITS else text
