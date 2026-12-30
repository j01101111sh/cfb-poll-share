"""Look up the poll in force at a moment, from what our sync had stored."""

from collections.abc import Iterable
from datetime import datetime

from stats.models import Game, Poll, PollType, SeasonType


def newest_known(polls: Iterable[Poll], as_of: datetime) -> Poll | None:
    """Return the newest of ``polls`` that was stored by ``as_of``.

    "Known" is ``first_seen_at``, when our sync first stored the poll. The
    latest is the highest week, with the postseason after the regular season.
    """
    known = [poll for poll in polls if poll.first_seen_at <= as_of]
    return max(
        known,
        key=lambda poll: (poll.season_type == SeasonType.POSTSEASON, poll.week),
        default=None,
    )


def poll_in_force(game: Game, poll_type: PollType, as_of: datetime) -> Poll | None:
    """Return the newest poll of ``poll_type`` known by ``as_of`` for the game's season.

    See ``newest_known`` for what "known" and "newest" mean.
    """
    return newest_known(
        Poll.objects.filter(season_id=game.season_id, poll_type=poll_type), as_of
    )
