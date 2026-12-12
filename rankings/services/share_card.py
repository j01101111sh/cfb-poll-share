"""A ranking's top teams as a shareable image card (#496).

The card shows the top 10 or 25 of the chosen week. Access is the caller's job.
The footer names the site and, only for an instance-public ranking, its
permalink, so an image never leaks a link-only or hidden ranking's address.
"""

from django.conf import settings

from core.services.share_card import CardRow, ShareCard
from rankings.models import RankingConfig, Visibility
from rankings.services.permalinks import permalink_url
from rankings.services.ranking_results import RankingResults

# The sizes people post: a top 10 or a top 25.
TOP_CHOICES = (10, 25)
DEFAULT_TOP = 10


def parse_top(raw: str) -> int:
    """Return the requested card size, or the default for anything unexpected."""
    return int(raw) if raw.isdigit() and int(raw) in TOP_CHOICES else DEFAULT_TOP


def ranking_card(config: RankingConfig, results: RankingResults, top: int) -> ShareCard:
    """Return the card for the first ``top`` rows of ``results``."""
    week = results.selected_week.label if results.selected_week else ""
    subtitle = ", ".join(part for part in (str(results.season), week) if part)
    subtitle = f"Top {min(top, len(results.rows))} · {subtitle}"
    rows = tuple(
        CardRow(
            marker=f"#{row.rank}",
            label=row.team,
            value="" if row.composite is None else f"{row.composite:.2f}",
        )
        for row in results.rows[:top]
    )
    footer = str(settings.SITE_NAME)
    if config.visibility == Visibility.INSTANCE_PUBLIC and not config.hidden_by_staff:
        footer += f" · {permalink_url(config, results)}"
    return ShareCard(
        title=config.title,
        subtitle=subtitle,
        rows=rows,
        footer=footer,
        name=f"ranking-{config.slug}-top{top}",
    )
