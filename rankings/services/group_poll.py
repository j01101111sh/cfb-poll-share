"""Build the weekly Group Poll from members' official ballots.

Each member may designate one of their own rankings as their ballot for a
season. When a poll week's official poll is stored, the sweep (or an explicit
call) turns every designated ballot into a stored copy of that ranking's top 25
for the week, scores them AP-style (``group_poll_scoring``) and stores the
result. A release is never rebuilt: later edits or deletions of a ranking, or of
an account, do not change a past poll.

No lookahead: a ranking that is not hand-ordered is read as of the poll week,
through the same path as the ranking's own results page, so games after the
week's first kickoff do not count for any week but the newest. The sweep builds
only the newest poll week of a season, as soon as it is stored. A hand-ordered
ranking (including consensus and adjusted ones) is for one week, so its owner
votes only in that week's poll. Nothing here calls CFBD.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.models import User
from rankings.models import (
    BALLOT_SIZE,
    Ballot,
    GroupPollBallot,
    GroupPollEntry,
    GroupPollPick,
    GroupPollRelease,
    RankingConfig,
)
from rankings.services.access import require_edit
from rankings.services.compute import resolve_season
from rankings.services.group_poll_scoring import tally
from rankings.services.ranking_results import PollWeek, build_results, poll_weeks
from stats.models import SeasonType, TeamSeason

logger = logging.getLogger(__name__)

_SEASON_TYPE_ORDER = {SeasonType.REGULAR: 0, SeasonType.POSTSEASON: 1}


def week_order(season_type: str, week: int) -> tuple[int, int]:
    """Return a sort key that puts the regular season before the postseason."""
    return (_SEASON_TYPE_ORDER.get(season_type, 2), week)


def designate_ballot(user: User, season_id: int, ranking: RankingConfig | None) -> None:
    """Make ``ranking`` ``user``'s ballot for ``season_id``, or clear it with ``None``.

    Only the ranking's owner may designate it, and only for its own season.

    Raises:
        PermissionDenied: If ``user`` does not own ``ranking``.
        ValidationError: If the ranking is for another season or hidden by staff.
    """
    if ranking is None:
        Ballot.objects.filter(voter=user, season_id=season_id).delete()
        return
    require_edit(user, ranking)
    if resolve_season(ranking) != season_id:
        raise ValidationError("That ranking is for a different season.")
    if ranking.hidden_by_staff:
        raise ValidationError("A hidden ranking cannot be a ballot.")
    Ballot.objects.update_or_create(
        voter=user, season_id=season_id, defaults={"ranking": ranking}
    )
    logger.info("User %s designated ranking %s for %s", user.pk, ranking.pk, season_id)


def ballot_ranks(config: RankingConfig, week: PollWeek) -> dict[int, int] | None:
    """Return the ranking's top 25 for ``week`` as ``{team season id: rank}``.

    ``None`` means the ranking does not vote that week: it is hidden, hand-ordered
    for another week, or has no ranked teams.
    """
    if config.hidden_by_staff:
        return None
    if config.is_manual and config.week_key != week.key:
        return None
    results = build_results(config, week.key)
    ranks = {r.team_season_id: r.rank for r in results.rows if r.rank <= BALLOT_SIZE}
    return ranks or None


def _previous_release(release: GroupPollRelease) -> GroupPollRelease | None:
    """Return the release just before ``release`` in the same season."""
    earlier = [
        r
        for r in GroupPollRelease.objects.filter(season_id=release.season_id)
        if week_order(r.season_type, r.week)
        < week_order(release.season_type, release.week)
    ]
    return max(earlier, key=lambda r: week_order(r.season_type, r.week), default=None)


@dataclass(frozen=True, slots=True)
class _Cast:
    """A ballot that voted: who, with what, and its ranks."""

    voter: User
    ranking: RankingConfig
    ranks: dict[int, int]


def _casts(season_id: int, week: PollWeek) -> list[_Cast]:
    """Return the designated ballots that vote in ``week``, voter name order."""
    casts: list[_Cast] = []
    ballots = Ballot.objects.filter(season_id=season_id, ranking__isnull=False)
    for ballot in ballots.select_related("voter", "ranking").order_by(
        "voter__username"
    ):
        if ballot.ranking is None:  # the query excludes these; keeps the type narrow
            continue
        ranks = ballot_ranks(ballot.ranking, week)
        if ranks is not None:
            casts.append(_Cast(ballot.voter, ballot.ranking, ranks))
    return casts


def publish_release(
    season_id: int, season_type: str, week: int
) -> GroupPollRelease | None:
    """Build the Group Poll for one stored poll week, once.

    Returns the release that exists for the week (never rebuilding it), a new
    one, or ``None`` when the week has no stored poll or no ballot votes.
    """
    existing = GroupPollRelease.objects.filter(
        season_id=season_id, season_type=season_type, week=week
    ).first()
    if existing is not None:
        return existing
    poll_week = next(
        (
            w
            for w in poll_weeks(season_id)
            if w.season_type == season_type and w.week == week
        ),
        None,
    )
    if poll_week is None:
        return None
    casts = _casts(season_id, poll_week)
    if not casts:
        return None
    team_seasons = {
        ts.pk: ts
        for ts in TeamSeason.objects.filter(
            pk__in={key for cast in casts for key in cast.ranks}
        ).select_related("team")
    }
    totals = tally(
        [cast.ranks for cast in casts],
        names={pk: ts.team.school for pk, ts in team_seasons.items()},
    )
    with transaction.atomic():
        release = GroupPollRelease.objects.create(
            season_id=season_id, season_type=season_type, week=week
        )
        for cast in casts:
            ballot = GroupPollBallot.objects.create(
                release=release,
                voter=cast.voter,
                voter_name=cast.voter.get_username(),
                ranking_title=cast.ranking.title[:120],
            )
            GroupPollPick.objects.bulk_create(
                GroupPollPick(ballot=ballot, team_season_id=key, rank=rank)
                for key, rank in cast.ranks.items()
            )
        previous = _previous_release(release)
        before: dict[int, int] = (
            {
                e.team_season_id: e.rank
                for e in previous.entries.filter(rank__lte=BALLOT_SIZE)
            }
            if previous
            else {}
        )
        GroupPollEntry.objects.bulk_create(
            GroupPollEntry(
                release=release,
                team_season_id=t.key,
                rank=t.rank,
                points=t.points,
                first_place_votes=t.first_place_votes,
                voters=t.voters,
                high=t.high,
                low=t.low,
                previous_rank=before.get(t.key),
            )
            for t in totals
        )
    logger.info(
        "Built group poll %s: %d ballots, %d teams", release.pk, len(casts), len(totals)
    )
    return release


def publish_due_releases() -> Sequence[GroupPollRelease]:
    """Build the newest poll week of every season that has ballots, if not yet built.

    Returns the releases created by this call.
    """
    created: list[GroupPollRelease] = []
    seasons = (
        Ballot.objects.filter(ranking__isnull=False)
        .values_list("season_id", flat=True)
        .distinct()
    )
    for season_id in seasons:
        weeks = poll_weeks(season_id)
        if not weeks:
            continue
        newest = weeks[-1]
        if GroupPollRelease.objects.filter(
            season_id=season_id, season_type=newest.season_type, week=newest.week
        ).exists():
            continue
        release = publish_release(season_id, newest.season_type, newest.week)
        if release is not None:
            created.append(release)
    return created
