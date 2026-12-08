"""A model's upcoming picks: what it has locked and what is still provisional.

A locked row is read from the ``Pick`` made when the game's lock window opened;
nothing about it is recomputed. A game that has not locked yet shows the
model's forecast as it would stand now (``preview_picks``), labelled
provisional, with the instant its lock window opens and closes. Nothing here is
stored. Times are aware UTC; the template shows them in the viewer's time zone.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone

from predictions.models import MissedLock, NoPickReason, Pick, PredictiveModel
from predictions.services.lock_window import lock_deadline, lock_lead
from predictions.services.preview import PreviewRow, preview_picks
from predictions.services.tracking import tracks_game
from stats.models import Game

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class UpcomingRow:
    """One upcoming game for one model.

    ``locked_at`` is set only for a locked pick (the moment it was made).
    ``deadline`` is when the lock window closes; ``opens_at`` when it opens.
    ``reason`` is set when the model made no call; ``missed`` marks a window
    that closed with no pick.
    """

    game: Game
    deadline: datetime
    opens_at: datetime
    locked: bool
    locked_at: datetime | None
    pick_home: bool | None
    margin: float | None
    home_win_probability: float | None
    toss_up: bool
    reason: NoPickReason | None
    missed: bool


@dataclass(frozen=True, slots=True)
class UpcomingPicks:
    """The upcoming rows for a model, soonest first, and the moment they describe."""

    model: PredictiveModel
    rows: tuple[UpcomingRow, ...]
    now: datetime

    @property
    def locked_count(self) -> int:
        """Return how many rows are locked picks."""
        return sum(1 for row in self.rows if row.locked)


def _times(game: Game, lead: timedelta) -> tuple[datetime, datetime] | None:
    """Return ``(opens_at, deadline)`` for a game, or None with no kickoff date."""
    deadline = lock_deadline(game)
    if deadline is None:
        return None
    return deadline - lead, deadline


def _locked_row(pick: Pick, lead: timedelta) -> UpcomingRow | None:
    """Return the row for a locked pick."""
    times = _times(pick.game, lead)
    if times is None:
        return None
    return UpcomingRow(
        game=pick.game,
        deadline=times[1],
        opens_at=times[0],
        locked=True,
        locked_at=pick.created_at,
        pick_home=pick.pick_home,
        margin=pick.margin,
        home_win_probability=pick.home_win_probability,
        toss_up=pick.toss_up,
        reason=NoPickReason(pick.no_pick_reason) if pick.no_pick_reason else None,
        missed=False,
    )


def _provisional_row(
    preview: PreviewRow, lead: timedelta, *, missed: bool
) -> UpcomingRow | None:
    """Return the row for a game that has not locked yet."""
    times = _times(preview.game, lead)
    if times is None:
        return None
    return UpcomingRow(
        game=preview.game,
        deadline=times[1],
        opens_at=times[0],
        locked=False,
        locked_at=None,
        pick_home=preview.pick_home,
        margin=preview.margin,
        home_win_probability=preview.home_win_probability,
        toss_up=preview.toss_up,
        reason=preview.reason,
        missed=missed,
    )


def upcoming_picks(
    model: PredictiveModel, *, now: datetime | None = None
) -> UpcomingPicks:
    """Return ``model``'s upcoming games, locked picks first by kickoff.

    Locked rows come from stored picks and are never recomputed. Games of the
    next week that the model tracks but has not locked yet are provisional.
    A retired model has no provisional rows because it makes no new picks.
    """
    moment = now or timezone.now()
    lead = lock_lead()
    rows: dict[int, UpcomingRow] = {}
    picks = (
        Pick.objects.filter(
            model=model,
            voided_at__isnull=True,
            game__start_date__gt=moment,
            game__completed=False,
            game__cancelled=False,
        )
        .select_related("game__home_team_season__team", "game__away_team_season__team")
        .order_by("game__start_date", "game_id")
    )
    for pick in picks:
        row = _locked_row(pick, lead)
        if row is not None:
            rows[pick.game_id] = row
    if model.retired_at is None:
        missed = set(
            MissedLock.objects.filter(model=model).values_list("game_id", flat=True)
        )
        for preview in preview_picks(model, now=moment).rows:
            game = preview.game
            if game.pk in rows or game.start_date is None:
                continue
            if not tracks_game(model, game.start_date):
                continue
            row = _provisional_row(preview, lead, missed=game.pk in missed)
            if row is not None:
                rows[game.pk] = row
    ordered = sorted(rows.values(), key=lambda r: (r.deadline, r.game.pk))
    logger.debug("Upcoming picks for model %s: %d rows", model.pk, len(ordered))
    return UpcomingPicks(model=model, rows=tuple(ordered), now=moment)
