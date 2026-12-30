"""Every finding of one data quality check, for the ops drill-down page."""

import re
from dataclasses import dataclass

from django.core.paginator import Page, Paginator
from django.urls import reverse

from stats.models import DataQualityFinding, Game, SyncRun, Team
from stats.services.stat_ranges import RANGES, range_for

PAGE_SIZE = 25

# What each check looks for, shown above its findings.
DESCRIPTIONS: dict[str, str] = {
    DataQualityFinding.Check.COMPLETED_WITHOUT_SCORE: (
        "Games marked completed that have no home or away score."
    ),
    DataQualityFinding.Check.DUPLICATE_GAME: (
        "Two or more games with the same two teams in the same season type and week."
    ),
    DataQualityFinding.Check.TEAM_WITHOUT_SEASON: (
        "Teams that have no season record in any season."
    ),
    DataQualityFinding.Check.STAT_OUT_OF_RANGE: (
        "Stat values that are not finite or outside the plausible range for their unit."
    ),
}

_ID_PATTERN = re.compile(r"\d+")
_VALUE_PATTERN = re.compile(
    r"Value (\S+) is outside the plausible range for unit (\w+)"
)


@dataclass(frozen=True, slots=True)
class FindingRow:
    """One finding with the links and numbers that explain it."""

    finding: DataQualityFinding
    # (label, URL) pairs to the games or team the finding names.
    links: tuple[tuple[str, str], ...]
    # Stat checks: the stored value and the allowed range, else empty.
    value: str = ""
    allowed: str = ""


@dataclass(frozen=True, slots=True)
class CheckDetail:
    """The run, the check and one page of its findings."""

    run: SyncRun
    check: str
    label: str
    description: str
    # Uncapped count from the run's summary; -1 means the check failed.
    total: int
    page: Page
    rows: tuple[FindingRow, ...]

    @property
    def capped(self) -> bool:
        """Return whether more issues were found than were stored."""
        return self.total > self.page.paginator.count


def check_label(check: str) -> str | None:
    """Return the display name of ``check``, or None when it is not a check."""
    label = dict(DataQualityFinding.Check.choices).get(check)
    return None if label is None else str(label)


def latest_checked_run() -> SyncRun | None:
    """Return the newest run the quality checks covered."""
    return SyncRun.objects.filter(quality_checked_at__isnull=False).first()


def _subject_ids(subject: str) -> set[int]:
    """Return the CFBD ids a finding's subject names."""
    return {int(found) for found in _ID_PATTERN.findall(subject)}


def _links(check: str, subjects: list[str]) -> list[tuple[tuple[str, str], ...]]:
    """Link the games or team each subject names, where they still exist.

    Returns one tuple of links per subject, from one query for all of them.
    """
    named = [_subject_ids(subject) for subject in subjects]
    ids = {found for wanted in named for found in wanted}
    if check == DataQualityFinding.Check.TEAM_WITHOUT_SEASON:
        teams = list(Team.objects.filter(cfbd_id__in=ids))
        return [
            tuple(
                (str(team), reverse("stats:team-profile", args=[team.pk]))
                for team in [t for t in teams if t.cfbd_id in wanted][:1]
            )
            for wanted in named
        ]
    if check in (
        DataQualityFinding.Check.COMPLETED_WITHOUT_SCORE,
        DataQualityFinding.Check.DUPLICATE_GAME,
    ):
        games = list(Game.objects.filter(cfbd_id__in=ids))
        return [
            tuple(
                (f"Game {game.cfbd_id}", reverse("stats:game-page", args=[game.pk]))
                for game in games
                if game.cfbd_id in wanted
            )
            for wanted in named
        ]
    return [()] * len(subjects)


def _value_and_range(check: str, subject: str, message: str) -> tuple[str, str]:
    """Read the value and allowed range out of an out-of-range stat finding.

    The range comes from ``range_for``, as in the check itself, so a stat key
    override wins over the unit's range. The key is the start of the subject.
    """
    if check != DataQualityFinding.Check.STAT_OUT_OF_RANGE:
        return "", ""
    found = _VALUE_PATTERN.search(message)
    if found is None:
        return "", ""
    value, unit = str(found.group(1)), str(found.group(2))
    key = subject.partition(" for ")[0]
    bounds = range_for(unit, key) if unit in RANGES else None
    allowed = f"{bounds[0]:g} to {bounds[1]:g} ({unit})" if bounds else unit
    return value, allowed


def build_check_detail(check: str, run: SyncRun, page_number: int) -> CheckDetail:
    """Return one page of the stored findings of ``check`` for ``run``."""
    findings = DataQualityFinding.objects.filter(sync_run=run, kind=check)
    page = Paginator(findings, PAGE_SIZE).get_page(page_number)
    links = _links(check, [finding.subject for finding in page.object_list])
    rows = []
    for finding, finding_links in zip(page.object_list, links, strict=True):
        value, allowed = _value_and_range(check, finding.subject, finding.message)
        rows.append(
            FindingRow(
                finding=finding,
                links=finding_links,
                value=value,
                allowed=allowed,
            )
        )
    return CheckDetail(
        run=run,
        check=check,
        label=str(check_label(check)),
        description=DESCRIPTIONS.get(check, ""),
        total=int(dict(run.quality_summary).get(check, 0)),
        page=page,
        rows=tuple(rows),
    )
