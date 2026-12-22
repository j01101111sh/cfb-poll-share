"""The stat builder's four steps: which one shows first and what Review lists."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from django.forms import BaseForm, BoundField

from rankings.forms.adjustment import ADJUST_FIELDS
from rankings.forms.game_filter import GAME_FILTER_FIELDS
from rankings.forms.prior_season import PRIOR_FIELDS
from rankings.services.builder import ComponentRow

BASICS = "basics"
STATS = "stats"
GAMES = "games"
REVIEW = "review"

# In the order the steps are shown.
BUILDER_STEPS: tuple[tuple[str, str], ...] = (
    (BASICS, "Basics"),
    (STATS, "Stats"),
    (GAMES, "Games & timing"),
    (REVIEW, "Review"),
)

_GAMES_FIELDS = frozenset((*PRIOR_FIELDS, *GAME_FILTER_FIELDS, *ADJUST_FIELDS))
# Share bar width in SVG user units.
_BAR_WIDTH = 100.0


@dataclass(frozen=True, slots=True)
class ShareSegment:
    """One stat's slice of the share bar, in SVG user units."""

    x: str
    width: str


def error_steps(form: BaseForm, row_problems: Sequence[str]) -> set[str]:
    """Return the steps that hold a problem, so the page can open and mark them."""
    steps = {GAMES if name in _GAMES_FIELDS else BASICS for name in form.errors}
    if row_problems:
        steps.add(STATS)
    return steps


def first_step(problem_steps: set[str], default: str) -> str:
    """Return the earliest step with a problem, or ``default`` when there is none."""
    return next(
        (name for name, _ in BUILDER_STEPS if name in problem_steps),
        default,
    )


def share_segments(rows: Sequence[ComponentRow]) -> list[ShareSegment]:
    """Return one segment per row, in row order; unreadable weights are empty."""
    segments: list[ShareSegment] = []
    start = 0.0
    for row in rows:
        width = (row.percent or 0.0) * _BAR_WIDTH / 100
        segments.append(ShareSegment(x=f"{start:.2f}", width=f"{width:.2f}"))
        start += width
    return segments


def _shown_value(bound: BoundField) -> str:
    """Return a field's value as the member reads it, or "" when it is unset."""
    value: Any = bound.value()
    if value is None or value == "" or value is False:
        return ""
    if value is True:
        return "Yes"
    choices = getattr(bound.field, "choices", None)
    if choices is None:
        return str(value)
    labels = {str(key): str(label) for key, label in choices}
    return labels.get(str(value), str(value))


def recipe_summary(
    form: BaseForm, rows: Sequence[ComponentRow]
) -> list[tuple[str, str]]:
    """Return ``(label, value)`` lines describing the unsaved recipe.

    Options the chosen mode does not read are left out, as are the title and
    anything unset.
    """
    lines: list[tuple[str, str]] = []
    prior_mode = str(form["prior_mode"].value() or "none")
    for bound in form:
        name = bound.name
        if name == "title":
            continue
        if name == "conference" and str(form["cohort"].value()) != "conference":
            continue
        if name == "prior_weight" and prior_mode not in {"fixed", "decaying"}:
            continue
        if name == "prior_decay_games" and prior_mode != "decaying":
            continue
        if value := _shown_value(bound):
            lines.append((str(bound.label), value))
    stats = ", ".join(
        f"{row.stat.label} {row.percent:.0f}%"
        for row in rows
        if row.percent is not None
    )
    if stats:
        lines.append(("Stats", stats))
    return lines
