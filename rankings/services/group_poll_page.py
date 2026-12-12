"""Read a stored Group Poll for the page and for the Reddit and Discord posts.

Everything comes from the stored release, so a page never changes after the poll
was built. Team names and voter names that people typed are escaped in posts.
"""

import logging
from dataclasses import dataclass

from django.conf import settings

from rankings.models import BALLOT_SIZE, GroupPollRelease
from rankings.services.group_poll import week_order
from rankings.services.reddit_post import escape_markdown
from stats.models import Season, SeasonType

logger = logging.getLogger(__name__)

_NEW = "NEW"
_FIRST = "—"


@dataclass(frozen=True, slots=True)
class PollRow:
    """One team's line: place, points and how it moved."""

    rank: int
    team: str
    points: int
    first_place_votes: int
    voters: int
    high: int
    low: int
    movement: str
    movement_description: str

    @property
    def spread(self) -> str:
        """Return the best and worst ballot rank, such as ``1-4``."""
        return str(self.high) if self.high == self.low else f"{self.high}-{self.low}"


@dataclass(frozen=True, slots=True)
class BallotLine:
    """One voter and the ranking they voted with."""

    voter: str
    ranking: str


@dataclass(frozen=True, slots=True)
class GroupPollPage:
    """A stored release ready to show."""

    season: int
    key: str
    label: str
    poll: tuple[PollRow, ...]
    receiving: tuple[PollRow, ...]
    ballots: tuple[BallotLine, ...]
    seasons: tuple[int, ...]
    weeks: tuple[tuple[str, str], ...]

    @property
    def receiving_text(self) -> str:
        """Return the teams that got votes below 25th, such as ``Texas 12, Utah 3``."""
        return ", ".join(f"{r.team} {r.points}" for r in self.receiving)


def week_label(season_type: str, week: int) -> str:
    """Return ``Week 5`` or ``Postseason 1``."""
    prefix = "Postseason" if season_type == SeasonType.POSTSEASON else "Week"
    return f"{prefix} {week}"


def movement(rank: int, previous: int | None, has_previous: bool) -> tuple[str, str]:
    """Return the short text and spoken form of a team's move since the last poll."""
    if not has_previous:
        return _FIRST, "first poll of the season"
    if previous is None:
        return _NEW, "new to the poll"
    change = previous - rank
    if change > 0:
        return f"+{change}", f"up {change} from {previous}"
    if change < 0:
        return f"{change}", f"down {-change} from {previous}"
    return "=", f"unchanged from {previous}"


def releases_of(season: int) -> list[GroupPollRelease]:
    """Return the season's releases, earliest first."""
    return sorted(
        GroupPollRelease.objects.filter(season_id=season),
        key=lambda r: week_order(r.season_type, r.week),
    )


def find_release(season: str, week: str) -> GroupPollRelease | None:
    """Return the release asked for, or the newest one when unspecified or unknown.

    ``season`` is a year and ``week`` a key such as ``regular-5``; with no
    season the newest season that has a poll is used.
    """
    years = list(Season.objects.filter(group_polls__isnull=False).distinct())
    if not years:
        return None
    wanted = next((y.year for y in years if str(y.year) == season), years[0].year)
    releases = releases_of(wanted)
    chosen = next((r for r in releases if r.key == week), None)
    return chosen or releases[-1]


def build_page(release: GroupPollRelease) -> GroupPollPage:
    """Return ``release`` as rows, with the seasons and weeks to choose from."""
    releases = releases_of(release.season_id)
    has_previous = release != releases[0]
    rows: list[PollRow] = []
    entries = release.entries.select_related("team_season__team")
    for entry in entries:
        text, spoken = movement(entry.rank, entry.previous_rank, has_previous)
        rows.append(
            PollRow(
                rank=entry.rank,
                team=entry.team_season.team.school,
                points=entry.points,
                first_place_votes=entry.first_place_votes,
                voters=entry.voters,
                high=entry.high,
                low=entry.low,
                movement=text,
                movement_description=spoken,
            )
        )
    return GroupPollPage(
        season=release.season_id,
        key=release.key,
        label=week_label(release.season_type, release.week),
        poll=tuple(r for r in rows if r.rank <= BALLOT_SIZE),
        receiving=tuple(r for r in rows if r.rank > BALLOT_SIZE),
        ballots=tuple(
            BallotLine(b.voter_name, b.ranking_title) for b in release.ballots.all()
        ),
        seasons=tuple(
            Season.objects.filter(group_polls__isnull=False)
            .distinct()
            .values_list("year", flat=True)
        ),
        weeks=tuple((r.key, week_label(r.season_type, r.week)) for r in releases),
    )


def _receiving_line(page: GroupPollPage) -> str:
    """Return the "also receiving votes" sentence, or an empty string."""
    if not page.receiving:
        return ""
    return f"Also receiving votes: {page.receiving_text}"


def reddit_table(page: GroupPollPage, title: str) -> str:
    """Return the poll as a Reddit Markdown table with its footer."""
    lines = [
        f"**{escape_markdown(title)}** ({page.season}, {page.label})",
        "",
        "| Rank | Team | Points | 1st | Move | High-low |",
        "|:-:|:--|--:|:-:|:-:|:-:|",
    ]
    lines.extend(
        f"| {r.rank} | {escape_markdown(r.team)} | {r.points} | {r.first_place_votes}"
        f" | {r.movement} | {r.spread} |"
        for r in page.poll
    )
    receiving = _receiving_line(page)
    if receiving:
        lines += ["", escape_markdown(receiving)]
    lines += ["", f"Made with {escape_markdown(str(settings.SITE_NAME))}", ""]
    return "\n".join(lines)


def discord_table(page: GroupPollPage, title: str) -> str:
    """Return the poll as a fixed-width block, since Discord draws no tables."""
    # A backtick in a name would end the code block early.
    teams = {r.rank: r.team.replace("`", "'") for r in page.poll}
    width = max((len(t) for t in teams.values()), default=4)
    lines = [f"**{escape_markdown(title)}** ({page.season}, {page.label})", "```"]
    lines.append(f"{'#':>2}  {'Team':<{width}}  {'Pts':>4}  {'1st':>3}  {'Move':>4}")
    lines.extend(
        f"{r.rank:>2}  {teams[r.rank]:<{width}}  {r.points:>4}  {r.first_place_votes:>3}"
        f"  {r.movement:>4}"
        for r in page.poll
    )
    lines.append("```")
    receiving = _receiving_line(page)
    if receiving:
        lines.append(escape_markdown(receiving))
    return "\n".join(lines).replace("@", "@​") + "\n"
