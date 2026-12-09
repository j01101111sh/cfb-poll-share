"""Enter and edit the real playoff field, and compare it with a ranking.

An admin types the seeds and the first kickoff by hand (Josh, 2026-12-08); it
is not derived from CFBD. The field is frozen at its first kickoff, so brackets
and their grading always see the field the playoff really started with.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from predictions.exceptions import BracketError
from predictions.models import PlayoffField, PlayoffSeed
from predictions.services.bracket_access import require_field_edit
from predictions.services.bracket_formats import UnknownFormatError, get_format
from rankings.models import RankingConfig
from rankings.services.access import Actor
from rankings.services.ranking_results import build_results
from stats.models import Season, TeamSeason

logger = logging.getLogger(__name__)


def save_field(
    actor: Actor,
    season: int,
    format_slug: str,
    seeds: Mapping[int, int],
    lock_at: datetime,
    *,
    now: datetime | None = None,
) -> PlayoffField:
    """Create or replace the field for ``season`` and ``format_slug``. Staff only.

    ``seeds`` maps each seed to a team season id. Every seed of the format must
    be filled with a different team of that season. The field cannot be created
    or changed once its first kickoff has passed, and ``lock_at`` must be in
    the future. Brackets already made keep their own copy of the field.
    """
    require_field_edit(actor)
    moment = now or timezone.now()
    try:
        fmt = get_format(format_slug)
    except UnknownFormatError:
        raise BracketError(f"Unknown bracket format {format_slug!r}.") from None
    if not Season.objects.filter(pk=season).exists():
        raise BracketError(f"There is no {season} season in the warehouse yet.")
    if set(seeds) != set(range(1, fmt.team_count + 1)):
        raise BracketError(
            f"Enter all {fmt.team_count} seeds, from 1 to {fmt.team_count}."
        )
    if len(set(seeds.values())) != len(seeds):
        raise BracketError("A team can only hold one seed.")
    valid = TeamSeason.objects.filter(pk__in=seeds.values(), season_id=season).count()
    if valid != len(seeds):
        raise BracketError(f"Every team must be a {season} team.")
    if lock_at <= moment:
        raise BracketError("The first kickoff must be in the future.")
    with transaction.atomic():
        field, created = PlayoffField.objects.select_for_update().get_or_create(
            season_id=season, format_slug=format_slug, defaults={"lock_at": lock_at}
        )
        if not created:
            if field.lock_at <= moment:
                raise BracketError("The playoff has started, so the field is locked.")
            field.lock_at = lock_at
            field.save(update_fields=["lock_at", "updated_at"])
            PlayoffSeed.objects.filter(field=field).delete()
        PlayoffSeed.objects.bulk_create(
            PlayoffSeed(field=field, seed=seed, team_season_id=team)
            for seed, team in sorted(seeds.items())
        )
    logger.info(
        "Playoff field %s %s saved by user %s",
        season,
        format_slug,
        getattr(actor, "pk", None),
    )
    return field


@dataclass(frozen=True, slots=True)
class WhatIfRow:
    """One seed of a what-if field next to the real one."""

    seed: int
    team_season_id: int | None
    team: str
    field_team_season_id: int | None
    field_team: str

    @property
    def same(self) -> bool:
        """Return whether the ranking and the real field agree on this seed."""
        return self.team_season_id == self.field_team_season_id


def whatif_field(ranking: RankingConfig, field: PlayoffField) -> list[WhatIfRow]:
    """Seed the top N of ``ranking`` in order and set each seed beside the real field.

    This is a what-if only: the ranking's order is the seed order, and the
    format's own selection rules (such as automatic conference-champion bids)
    are not applied, because the champions are not in the warehouse. Raises
    ``BracketError`` if the ranking is for another season.
    """
    fmt = get_format(field.format_slug)
    results = build_results(ranking)
    if results.season != field.season_id:
        raise BracketError(
            f"That ranking is for {results.season}, not {field.season_id}."
        )
    names = {
        team_season.pk: team_season.team.school
        for team_season in TeamSeason.objects.filter(
            pk__in=[row.team_season_id for row in results.rows[: fmt.team_count]]
            + [seed.team_season_id for seed in PlayoffSeed.objects.filter(field=field)]
        ).select_related("team")
    }
    real = {
        seed.seed: seed.team_season_id
        for seed in PlayoffSeed.objects.filter(field=field)
    }
    ranked = [row.team_season_id for row in results.rows[: fmt.team_count]]
    rows: list[WhatIfRow] = []
    for seed in range(1, fmt.team_count + 1):
        mine = ranked[seed - 1] if seed <= len(ranked) else None
        theirs = real.get(seed)
        rows.append(
            WhatIfRow(
                seed=seed,
                team_season_id=mine,
                team=names.get(mine, "") if mine is not None else "",
                field_team_season_id=theirs,
                field_team=names.get(theirs, "") if theirs is not None else "",
            )
        )
    return rows
