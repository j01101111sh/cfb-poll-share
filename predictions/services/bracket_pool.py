"""The bracket pool: members' hand-made brackets and models' brackets, one table.

Everything is graded by the existing bracket grading (``bracket_grading``), so a
member and a model are scored by the same rules: a correct pick earns its
round's points and a pick scores only if that team wins that game. The committee
seed baseline is shown beside the entries but never ranked.

A hand-made bracket is not a predictive model and is never part of the
predictive leaderboard (ADR 0016); this table is the only place the two meet.
"""

import logging
from dataclasses import dataclass
from enum import StrEnum

from accounts.services.member_names import member_name
from predictions.models import PlayoffField
from predictions.services.bracket_access import listed_brackets
from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_grading import (
    BracketGrade,
    grade_bracket,
    grade_picks,
)
from predictions.services.bracket_page import field_standing
from predictions.services.bracket_real import field_seeds
from predictions.services.bracket_scenarios import EntryFate, Scenarios, pool_scenarios
from predictions.services.bracket_view import school_names
from predictions.services.human_bracket import (
    current_picks,
    listed_entries,
)
from predictions.services.human_bracket_view import entry_layout
from rankings.services.access import Actor

logger = logging.getLogger(__name__)


class EntryKind(StrEnum):
    """Who made a pool entry."""

    MEMBER = "member"
    MODEL = "model"


@dataclass(frozen=True, slots=True)
class PoolRow:
    """One ranked entry of the pool.

    ``url_name`` and ``slug`` build the link to the bracket. ``rank`` is shared
    on equal points, so two entries tied for first are both ``1``.
    """

    rank: int
    key: str
    kind: EntryKind
    label: str
    owner: str
    url_name: str
    slug: str
    grade: BracketGrade
    picks_made: int
    fate: EntryFate | None


@dataclass(frozen=True, slots=True)
class _Draft:
    """An entry before ranking: everything a row has except rank and fate."""

    key: str
    kind: EntryKind
    label: str
    owner: str
    url_name: str
    slug: str
    grade: BracketGrade
    picks_made: int


@dataclass(frozen=True, slots=True)
class Pool:
    """The ranked rows, the baseline and the scenarios (None until they are set)."""

    rows: tuple[PoolRow, ...]
    chalk: BracketGrade
    scenarios: Scenarios | None


def build_pool(user: Actor, field: PlayoffField, fmt: BracketFormat) -> Pool:
    """Return the pool for ``field`` as ``user`` may see it.

    Public and the viewer's own entries, hand-made and model-made, ranked by
    points and then by best case. Scenarios appear once the semifinals are set.
    """
    standing = field_standing(field, fmt)
    seeds = field_seeds(field)
    unranked: list[_Draft] = []
    picks_by_key: dict[str, dict[str, int | None]] = {}
    for bracket in (
        listed_brackets(user, field)
        .select_related("model", "owner")
        .prefetch_related("picks")
    ):
        grade = grade_bracket(bracket, fmt, standing.real, list(bracket.picks.all()))
        key = f"model-{bracket.pk}"
        picks_by_key[key] = {
            pick.slot: pick.picked_team_season_id for pick in bracket.picks.all()
        }
        unranked.append(
            _Draft(
                key,
                EntryKind.MODEL,
                bracket.name,
                f"{bracket.model.name} · {member_name(bracket.owner)}",
                "predictions:bracket",
                bracket.slug,
                grade,
                len(picks_by_key[key]),
            )
        )
    for entry in (
        listed_entries(user, field).select_related("owner").prefetch_related("picks")
    ):
        valid = entry_layout(fmt, seeds, current_picks(entry)).picks
        key = f"member-{entry.pk}"
        picks_by_key[key] = dict(valid)
        unranked.append(
            _Draft(
                key,
                EntryKind.MEMBER,
                entry.name,
                member_name(entry.owner),
                "predictions:entry",
                entry.slug,
                grade_picks(fmt, valid, standing.real),
                len(valid),
            )
        )
    unranked.sort(
        key=lambda row: (-row.grade.earned, -row.grade.best_case, row.label, row.key)
    )
    names = school_names(set(seeds.values()))
    scenarios = pool_scenarios(fmt, seeds, standing.real, picks_by_key, names)
    rows: list[PoolRow] = []
    for index, draft in enumerate(unranked):
        # Equal points share a rank; the next distinct score skips ahead.
        rank = (
            rows[-1].rank
            if rows and rows[-1].grade.earned == draft.grade.earned
            else index + 1
        )
        rows.append(
            PoolRow(
                rank=rank,
                key=draft.key,
                kind=draft.kind,
                label=draft.label,
                owner=draft.owner,
                url_name=draft.url_name,
                slug=draft.slug,
                grade=draft.grade,
                picks_made=draft.picks_made,
                fate=scenarios.fates[draft.key] if scenarios is not None else None,
            )
        )
    return Pool(rows=tuple(rows), chalk=standing.chalk, scenarios=scenarios)
