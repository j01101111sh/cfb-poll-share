"""Human-assisted rankings: start from a computed order, then nudge it by hand.

An adjusted ranking is a hand-ordered ranking (``mode`` ``manual``) that also
remembers the ranking it came from. Each entry stores the base ranking's place
when the copy was made (``computed_rank``), so the computed order, the final
order and the number of places moved are all visible. The base ranking is never
changed.

The owner may move teams, pin a team to its slot and add notes. Teams cannot be
added or removed. Nothing here calls CFBD.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction

from rankings.models import ManualRankingEntry, Mode, RankingConfig, Visibility
from rankings.models.manual_ranking_entry import MAX_NOTE_LENGTH
from rankings.services.access import require_edit, require_view
from rankings.services.manual import MAX_TEAMS, Direction
from rankings.services.ranking_results import build_results
from stats.models import Team, TeamSeason

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AdjustRow:
    """One team in the order being adjusted."""

    team: Team
    computed_rank: int | None
    note: str = ""
    pinned: bool = False
    error: str = ""

    def moved_from(self, position: int) -> int | None:
        """Return places gained (positive) or lost, or None without a computed rank."""
        if self.computed_rank is None:
            return None
        return self.computed_rank - position


def create_adjusted(user: User, base: RankingConfig, week: str = "") -> RankingConfig:
    """Copy the top teams of ``base`` into a new adjustable ranking owned by ``user``.

    The order is ``base``'s results for ``week`` (the latest poll week when blank),
    at most 25 teams. The copy starts ``link_only``.

    Raises:
        PermissionDenied: If ``user`` may not open ``base``.
        ValidationError: If ``base`` has no ranked teams or there is no poll week.
    """
    require_view(user, base)
    results = build_results(base, week)
    selected = results.selected_week
    if selected is None:
        raise ValidationError("There is no poll week to adjust this ranking for yet.")
    top = results.rows[:MAX_TEAMS]
    if not top:
        raise ValidationError("This ranking has no ranked teams to adjust.")
    team_ids = dict(
        TeamSeason.objects.filter(pk__in=[r.team_season_id for r in top]).values_list(
            "pk", "team_id"
        )
    )
    with transaction.atomic():
        config = RankingConfig.objects.create(
            owner=user,
            title=f"{base.title} (adjusted)"[:120],
            season=base.season,
            cohort=base.cohort,
            conference=base.conference,
            normalization=base.normalization,
            missing_policy=base.missing_policy,
            visibility=Visibility.LINK_ONLY,
            mode=Mode.MANUAL,
            week_season_type=selected.season_type,
            week=selected.week,
            adjusted_from=base,
        )
        ManualRankingEntry.objects.bulk_create(
            ManualRankingEntry(
                config=config,
                team_id=team_ids[row.team_season_id],
                position=row.rank,
                computed_rank=row.rank,
                note=row.note,
            )
            for row in top
        )
        config.save()  # refresh config_hash now the order exists
    logger.info(
        "Adjusted ranking %s started from %s by user %s", config.pk, base.pk, user.pk
    )
    return config


def stored_rows(config: RankingConfig) -> list[AdjustRow]:
    """Return the saved order of an adjusted ranking."""
    return [
        AdjustRow(
            team=e.team, computed_rank=e.computed_rank, note=e.note, pinned=e.pinned
        )
        for e in config.manual_entries.select_related("team")
    ]


def parse_adjust_rows(
    config: RankingConfig,
    team_ids: Sequence[str],
    notes: Sequence[str],
    pinned_ids: Sequence[str],
) -> list[AdjustRow]:
    """Return the posted order as rows.

    Computed ranks come from the saved entries, never from the browser. Ids that
    are not part of the ranking are dropped and a team listed twice keeps its
    first place.
    """
    saved = {e.team_id: e for e in config.manual_entries.select_related("team")}
    pinned = set(pinned_ids)
    rows: list[AdjustRow] = []
    seen: set[int] = set()
    for index, raw in enumerate(team_ids):
        try:
            team_id = int(raw)
        except ValueError:
            continue
        entry = saved.get(team_id)
        if entry is None or team_id in seen:
            continue
        seen.add(team_id)
        rows.append(
            AdjustRow(
                team=entry.team,
                computed_rank=entry.computed_rank,
                note=(notes[index] if index < len(notes) else "").strip(),
                pinned=raw in pinned,
            )
        )
    return rows


def move_adjusted(
    rows: list[AdjustRow], team_id: str, direction: Direction
) -> list[AdjustRow]:
    """Move a team one step, jumping over pinned teams, which keep their slots.

    A pinned team cannot be moved; unpin it first. Moving past either end changes
    nothing.
    """
    ids = [str(r.team.pk) for r in rows]
    if team_id not in ids or rows[ids.index(team_id)].pinned:
        return rows
    index = ids.index(team_id)
    step = -1 if direction == "up" else 1
    target = index + step
    while 0 <= target < len(rows) and rows[target].pinned:
        target += step
    if not 0 <= target < len(rows):
        return rows
    moved = list(rows)
    moved[index], moved[target] = moved[target], moved[index]
    return moved


def adjust_errors(
    config: RankingConfig, rows: Sequence[AdjustRow], max_move: int | None
) -> list[str]:
    """Check ``rows`` against the saved ranking, setting each row's ``error``.

    The same teams must be present; a team pinned in the saved ranking must stay
    in its slot unless it was unpinned; notes are at most 280 characters; and no
    team may move more than ``max_move`` places from its computed rank.
    """
    saved = {e.team_id: e for e in config.manual_entries.all()}
    problems: list[str] = []
    if {r.team.pk for r in rows} != set(saved):
        problems.append("Teams can be moved but not added or removed.")
    for position, row in enumerate(rows, start=1):
        entry = saved.get(row.team.pk)
        if (
            entry is not None
            and entry.pinned
            and row.pinned
            and entry.position != position
        ):
            row.error = f"Pinned to place {entry.position}. Unpin it to move it."
        elif len(row.note) > MAX_NOTE_LENGTH:
            row.error = f"Notes can be at most {MAX_NOTE_LENGTH} characters."
        elif (
            max_move is not None
            and row.computed_rank is not None
            and abs(row.computed_rank - position) > max_move
        ):
            row.error = f"Moved more than {max_move} places from computed rank {row.computed_rank}."
        if row.error:
            problems.append(f"{row.team.school}: {row.error}")
    return problems


def save_adjusted(
    config: RankingConfig, user: User, rows: Sequence[AdjustRow], max_move: int | None
) -> RankingConfig:
    """Save the adjusted order, pins, notes and move limit; positions become 1, 2, 3 ...

    Computed ranks are kept as they were. Only the owner may save.

    Raises:
        PermissionDenied: If ``user`` does not own ``config``.
    """
    require_edit(user, config)
    with transaction.atomic():
        config.max_move = max_move
        config.save()
        for position, row in enumerate(rows, start=1):
            config.manual_entries.filter(team=row.team).update(
                position=position, note=row.note, pinned=row.pinned
            )
        config.save()
    logger.info("Saved adjusted ranking %s with %d teams", config.pk, len(rows))
    return config
