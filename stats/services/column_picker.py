"""Choose which stats a leaderboard shows in each row (E6-06).

The choice travels in the URL as ``cols``, a comma-separated list of stat keys
in display order, so a view can be shared or bookmarked. A missing, empty or
wholly invalid ``cols`` means the category's default columns. The sort stat is
always shown, first. Stats not chosen stay in each row's drawer.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from stats.models import StatDefinition

MAX_COLUMNS = 6
# Columns shown by default: the sort stat and the next two stats of the category.
DEFAULT_COLUMNS = 3
PARAM = "cols"
# Parameters the picker form does not carry as hidden fields.
_NOT_CARRIED = frozenset({PARAM, "page"})


@dataclass(frozen=True, slots=True, kw_only=True)
class ColumnChoice:
    """One checkbox of the picker."""

    key: str
    label: str
    checked: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class OrderItem:
    """One reorderable column and the links that move it one place.

    A link is None when the column cannot move that way (first or last).
    "Left" is towards the sort stat, which always leads and never moves.
    """

    key: str
    label: str
    left_href: str | None
    right_href: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SavePanel:
    """The "save as my default" controls, shown to signed-in members only.

    ``cols`` is what is on screen now, and ``filters`` the board's other
    settings, so the save returns to the same view.
    """

    board: str
    category: str
    cols: str
    filters: tuple[tuple[str, str], ...]
    has_saved: bool
    using_saved: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RowColumns:
    """The stats shown in each row and where that choice came from."""

    shown: list[str]
    customised: bool
    from_url: bool
    using_saved: bool


def resolve_row_columns(
    url_cols: str | None, saved: str | None, available: Sequence[str], sort_key: str
) -> RowColumns:
    """Pick the row stats: the URL's ``cols``, else the saved default, else defaults."""
    from_url = bool(parse_columns(url_cols))
    shown, customised = choose_columns(
        url_cols if from_url else saved, available, sort_key
    )
    return RowColumns(
        shown=shown,
        customised=customised,
        from_url=from_url,
        using_saved=customised and not from_url,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ColumnPicker:
    """What the template needs to draw the picker form.

    ``hidden`` carries the other parameters through the form, so applying it
    keeps the season, filters and sort. ``reset_href`` goes back to the default
    columns.
    """

    choices: tuple[ColumnChoice, ...]
    hidden: tuple[tuple[str, str], ...]
    reset_href: str
    customised: bool
    max_columns: int = MAX_COLUMNS
    save: SavePanel | None = None
    order: tuple[OrderItem, ...] = ()


def parse_columns(raw: str | None) -> list[str]:
    """Split ``cols`` into unique, non-empty stat keys, keeping the order."""
    seen: dict[str, None] = {}
    for part in (raw or "").split(","):
        if key := part.strip():
            seen.setdefault(key)
    return list(seen)


def choose_columns(
    raw: str | None, available: Sequence[str], sort_key: str
) -> tuple[list[str], bool]:
    """Return the stat keys to show in each row, and whether they were chosen.

    Args:
        raw: The ``cols`` value, or None.
        available: The category's stat keys in default order.
        sort_key: The stat the board is ranked by; always first.

    Unknown keys are dropped and at most ``MAX_COLUMNS`` are kept. With nothing
    valid chosen the default is the sort stat plus the next stats of the
    category.
    """
    known = set(available)
    picked = [k for k in parse_columns(raw) if k in known and k != sort_key]
    if not picked:
        rest = [k for k in available if k != sort_key]
        return [sort_key, *rest][:DEFAULT_COLUMNS], False
    return [sort_key, *picked][:MAX_COLUMNS], True


def build_picker(
    params: Mapping[str, str],
    definitions: Mapping[str, StatDefinition],
    available: Sequence[str],
    shown: Sequence[str],
    *,
    customised: bool,
    reset_href: str,
    save: SavePanel | None = None,
    order_href: Callable[[str], str] | None = None,
) -> ColumnPicker:
    """Return the picker for a category with ``shown`` as the current columns.

    ``order_href`` turns a ``cols`` value into a link, which gives each column
    after the sort stat plain "move left/right" links (they work without
    JavaScript). The checkboxes list the shown stats first, in order, once the
    columns are customised, so applying them keeps the order.
    """
    carried = tuple(
        (key, value)
        for key, value in params.items()
        if value and key not in _NOT_CARRIED
    )
    listed = (
        [*shown, *(k for k in available if k not in shown)] if customised else available
    )
    return ColumnPicker(
        choices=tuple(
            ColumnChoice(key=key, label=definitions[key].label, checked=key in shown)
            for key in listed
        ),
        order=_order_items(definitions, shown, order_href),
        hidden=carried,
        reset_href=reset_href,
        customised=customised,
        save=save,
    )


def _order_items(
    definitions: Mapping[str, StatDefinition],
    shown: Sequence[str],
    order_href: Callable[[str], str] | None,
) -> tuple[OrderItem, ...]:
    """Return the movable columns (everything after the sort stat) with links."""
    movable = list(shown[1:])
    if order_href is None or len(movable) < 2:
        return ()

    def moved(index: int, step: int) -> str | None:
        """Link to the order with the column at ``index`` swapped ``step`` places."""
        target = index + step
        if not 0 <= target < len(movable):
            return None
        swapped = list(movable)
        swapped[index], swapped[target] = swapped[target], swapped[index]
        return order_href(",".join(swapped))

    return tuple(
        OrderItem(
            key=key,
            label=definitions[key].label,
            left_href=moved(i, -1),
            right_href=moved(i, 1),
        )
        for i, key in enumerate(movable)
    )
