"""Turn ranking results into the table the results page renders."""

from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.services.tables import Column, Table, build_table
from rankings.services.ranking_results import (
    ComponentInfo,
    PollDelta,
    RankingResults,
    RatingCell,
    ResultRow,
)

# Width of the bar drawing in SVG user units; bars grow out from the middle.
BAR_WIDTH = 100
BAR_HEIGHT = 12


def contribution_bar(value: float, label: str, scale: float) -> SafeString:
    """Return an SVG bar for a contribution, growing right (good) or left (bad).

    ``scale`` is the largest absolute contribution on the page, so every bar is
    drawn on the same scale. The bar has no inline style: sizes are attributes.
    """
    half = BAR_WIDTH / 2
    length = 0.0 if scale == 0 else min(abs(value) / scale, 1.0) * half
    x = half if value >= 0 else half - length
    fill = "fill-success" if value >= 0 else "fill-danger"
    return format_html(
        '<span class="inline-flex items-center gap-2">'
        '<svg class="h-3 w-24 shrink-0" viewBox="0 0 {w} {h}" role="img" '
        'aria-label="{label}: {text}" preserveAspectRatio="none">'
        '<rect x="0" y="0" width="{w}" height="{h}" class="fill-surface-muted" />'
        '<rect x="{x}" y="0" width="{length}" height="{h}" class="{fill}" />'
        '<rect x="{half}" y="0" width="1" height="{h}" class="fill-ink-muted" />'
        "</svg>"
        '<span class="tabular-nums">{text}</span></span>',
        w=BAR_WIDTH,
        h=BAR_HEIGHT,
        label=label,
        text=f"{value:+.2f}",
        x=round(x, 2),
        length=round(length, 2),
        fill=fill,
        half=half,
    )


def delta_badge(delta: PollDelta) -> SafeString:
    """Return a delta such as ``▲3`` with a spoken description."""
    colour = {"up": "text-success", "down": "text-danger"}.get(
        delta.kind, "text-ink-muted"
    )
    return format_html(
        '<span class="{colour} font-semibold" title="{description}">'
        '<span aria-hidden="true">{text}</span>'
        '<span class="sr-only">{description}</span></span>',
        colour=colour,
        text=delta.text,
        description=delta.description,
    )


def _rating_text(cell: RatingCell) -> str:
    """Return a rating as ``#5 · 18.4`` (rank by value, then the value)."""
    if cell.value is None or cell.rank is None:
        return "—"
    return f"#{cell.rank} · {cell.value:.1f}"


def _computed_text(row: ResultRow) -> str:
    """Return the base ranking's place, with a pin mark if the team is pinned."""
    text = "—" if row.computed_rank is None else str(row.computed_rank)
    return f"{text} (pinned)" if row.pinned else text


def _moved_badge(row: ResultRow) -> SafeString:
    """Return the places the owner moved a team, such as ``▲2``, with a spoken form."""
    moved = row.moved
    if moved is None:
        text, spoken, colour = "—", "not in the computed ranking", "text-ink-muted"
    elif moved == 0:
        text, spoken, colour = "=", "not moved", "text-ink-muted"
    elif moved > 0:
        text, spoken, colour = f"▲{moved}", f"moved up {moved} places", "text-success"
    else:
        text, spoken, colour = (
            f"▼{-moved}",
            f"moved down {-moved} places",
            "text-danger",
        )
    return format_html(
        '<span class="{colour} font-semibold" title="{spoken}">'
        '<span aria-hidden="true">{text}</span>'
        '<span class="sr-only">{spoken}</span></span>',
        colour=colour,
        text=text,
        spoken=spoken,
    )


def _component_column(info: ComponentInfo) -> Column:
    """Return the drawer column that shows one component's contribution."""
    return Column(label=f"{info.label} ({info.weight_share:.0%})", secondary=True)


def _input_column(info: ComponentInfo) -> Column:
    """Return the drawer column that shows one stat a formula reads."""
    return Column(label=info.label, numeric=True, secondary=True)


def _input_text(value: float | None) -> str:
    """Return a stat value for the drawer, or a dash when the team has none."""
    return "—" if value is None else f"{value:,.2f}"


def _score_text(row: ResultRow, results: RankingResults) -> str:
    """Return a team's score: signed for weighted rankings, plain for a formula."""
    if row.composite is None:
        return "—"
    return f"{row.composite:,.2f}" if results.formula else f"{row.composite:+.2f}"


def build_results_table(results: RankingResults) -> Table:
    """Build the ranked table: rank and team stay put, bars sit in the drawer."""
    scored = any(row.composite is not None for row in results.rows)
    noted = any(row.note for row in results.rows)
    columns = (
        Column(label="Rank", numeric=True, frozen=True),
        Column(label="Team", frozen=True),
        *(
            (
                Column(label="Computed", numeric=True),
                Column(label="Moved", numeric=True),
            )
            if results.adjusted
            else ()
        ),
        *((Column(label="Score", numeric=True),) if scored or not results.rows else ()),
        *(Column(label=f"{c.name} Δ", numeric=True) for c in results.poll_columns),
        *(Column(label=f"{c.name} Δ", numeric=True) for c in results.rating_columns),
        Column(label="Conference", secondary=True),
        *((Column(label="Note", secondary=True),) if noted else ()),
        *(
            Column(label=f"{c.name} rating", numeric=True, secondary=True)
            for c in results.rating_columns
        ),
        *(_component_column(info) for info in results.components),
        *(_input_column(info) for info in results.inputs),
    )
    rows = [
        (
            row.rank,
            row.team,
            *((_computed_text(row), _moved_badge(row)) if results.adjusted else ()),
            *((_score_text(row, results),) if scored or not results.rows else ()),
            *(delta_badge(row.deltas[c.poll_type]) for c in results.poll_columns),
            *(delta_badge(row.ratings[c.system].delta) for c in results.rating_columns),
            row.conference or "—",
            *((row.note or "—",) if noted else ()),
            *(_rating_text(row.ratings[c.system]) for c in results.rating_columns),
            *(
                contribution_bar(
                    row.contributions[info.key], info.label, results.max_contribution
                )
                for info in results.components
            ),
            *(_input_text(row.inputs.get(info.key)) for info in results.inputs),
        )
        for row in results.rows
    ]
    return build_table(
        caption="Custom ranking compared with the polls",
        columns=columns,
        rows=rows,
        empty_title="No teams ranked",
        empty_message=(
            "This ranking has no stats yet, or no team has the stats it needs."
        ),
        table_id="ranking-results",
    )
