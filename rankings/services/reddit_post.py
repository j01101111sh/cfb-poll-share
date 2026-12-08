"""A ranking's results as a Markdown post for Reddit (E11-08).

The layout follows the r/CFB poll posts: a bold title line, a table with rank,
team, record, score and how the ranking compares with each poll, and a footer.
Everything that came from a person (titles, team names) is escaped so it cannot
break the table or inject links. The footer links back to the ranking only when
anyone on the instance may open it: an unlisted or hidden ranking never has its
permalink written into a post.

Records come from counted games, as of the week's cutoff when the ranking is
as of a past week. Nothing here calls CFBD.
"""

import re
from dataclasses import dataclass

from django.conf import settings

from rankings.models import RankingConfig, Visibility
from rankings.services.permalinks import permalink_url
from rankings.services.ranking_results import RankingResults, ResultRow, build_results
from stats.services.game_totals import GAMES_KEY, LOSSES_KEY, WINS_KEY, game_totals

# Characters that mean something in Reddit Markdown or inside a table cell.
_MARKDOWN = re.compile(r"([\\`*_\[\]()<>#~|&^])")
_LEGEND = "▲3 means the ranking puts a team 3 places above the poll, ▼5 five below, NR not ranked."


@dataclass(frozen=True, slots=True)
class RedditPost:
    """The finished post and the name to save it under."""

    text: str
    entity: str
    season: int


def escape_markdown(value: str) -> str:
    """Return ``value`` safe to write in a Markdown table cell or heading.

    Backslash-escapes Markdown punctuation and turns line breaks into spaces,
    since a newline would end the table row.
    """
    flat = " ".join(value.split())
    return _MARKDOWN.sub(r"\\\1", flat)


def _record(totals: dict[str, float] | None) -> str:
    """Return ``W-L`` (``W-L-T`` with ties) or a dash for a team with no games."""
    if totals is None or not totals[GAMES_KEY]:
        return "—"
    wins, losses = int(totals[WINS_KEY]), int(totals[LOSSES_KEY])
    ties = int(totals[GAMES_KEY]) - wins - losses
    return f"{wins}-{losses}" + (f"-{ties}" if ties else "")


def _week_label(results: RankingResults) -> str:
    """Return the poll week the post is for, or an empty string."""
    return results.selected_week.label if results.selected_week else ""


def _shareable(config: RankingConfig) -> bool:
    """Return whether the ranking's permalink may be written into a post."""
    return (
        config.visibility == Visibility.INSTANCE_PUBLIC and not config.hidden_by_staff
    )


def _row_line(
    row: ResultRow, record: str, show_score: bool, polls: tuple[str, ...]
) -> str:
    """Return one table row as Markdown."""
    cells = [str(row.rank), escape_markdown(row.team), record]
    if show_score:
        cells.append("—" if row.composite is None else f"{row.composite:.2f}")
    cells.extend(row.deltas[poll].text for poll in polls)
    return "| " + " | ".join(cells) + " |"


def reddit_post(config: RankingConfig, week: str = "", poll: str = "") -> RedditPost:
    """Return the Markdown post for ``config`` at the chosen week and poll.

    Access is the caller's job. A ranking has at most one row per team, so the
    post is bounded by the number of teams (a few hundred).
    """
    results = build_results(config, week, poll)
    cutoff = results.as_of.cutoff if results.as_of else None
    totals = game_totals(
        team_season_ids=[r.team_season_id for r in results.rows], as_of=cutoff
    )
    show_score = any(r.composite is not None for r in results.rows)
    released = tuple(c for c in results.poll_columns if c.released)
    polls = tuple(c.poll_type for c in released)

    heading = ", ".join(
        part for part in (str(results.season), _week_label(results)) if part
    )
    lines = [f"**{escape_markdown(config.title)}** ({heading})", ""]
    header = ["Rank", "Team", "Record"]
    align = [":-:", ":--", ":-:"]
    if show_score:
        header.append("Score")
        align.append("--:")
    for column in released:
        header.append(f"vs {escape_markdown(column.name)}")
        align.append(":-:")
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(align) + "|")
    lines.extend(
        _row_line(row, _record(totals.get(row.team_season_id)), show_score, polls)
        for row in results.rows
    )
    if released:
        lines += ["", f"^({_LEGEND})"]
    footer = f"Made with {escape_markdown(str(settings.SITE_NAME))}"
    if _shareable(config):
        footer += f": {permalink_url(config, results)}"
    lines += ["", footer, ""]
    return RedditPost(
        text="\n".join(lines),
        entity=f"ranking-{config.slug}-reddit",
        season=results.season,
    )
