"""Look up the poll in force at a moment, from what our sync had stored."""

from datetime import datetime

from stats.models import Game, Poll, PollType, SeasonType


def poll_in_force(game: Game, poll_type: PollType, as_of: datetime) -> Poll | None:
    """Return the newest poll of ``poll_type`` known by ``as_of`` for the game's season.

    "Known" is ``first_seen_at``, when our sync first stored the poll. The
    latest is the highest week, with the postseason after the regular season.
    """
    polls: list[Poll] = list(
        Poll.objects.filter(
            season_id=game.season_id, poll_type=poll_type, first_seen_at__lte=as_of
        )
    )
    ordered = sorted(
        polls, key=lambda poll: (poll.season_type == SeasonType.POSTSEASON, poll.week)
    )
    return ordered[-1] if ordered else None
