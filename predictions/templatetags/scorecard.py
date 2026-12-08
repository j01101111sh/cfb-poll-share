"""Template filters for the model scorecard."""

from django import template

register = template.Library()

DASH = "\u2013"


@register.filter
def pct(value: float | None) -> str:
    """Format a 0 to 1 rate as a percentage with one decimal, or a dash."""
    if value is None:
        return DASH
    return f"{value * 100:.1f}%"


@register.filter
def points(value: float | None) -> str:
    """Format a rate difference as signed percentage points, or a dash."""
    if value is None:
        return DASH
    return f"{value * 100:+.1f} pts"


@register.filter
def metric(value: float | None) -> str:
    """Format a calibration value to three decimals, or a dash."""
    if value is None:
        return DASH
    return f"{value:.3f}"
