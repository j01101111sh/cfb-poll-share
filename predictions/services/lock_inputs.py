"""Read the inputs that many picks share once per lock sweep.

Every game of a sweep reads the same rating releases and polls, and models with
the same recipe read the same box scores. A ``LockInputs`` keeps what it has
read for the length of one run, so each of these is read once however many games
and models there are.

No lookahead: lines, ratings and team scores are keyed by the moment they were
read for. Poll releases are kept whole and filtered again for each moment asked,
and a release's entries are read only once that filter has picked it. A lookup
for an earlier moment can therefore never be answered with what a later one saw.

Make a new one for each run. A sync can add rows at any time, so a kept
instance would go stale.
"""

import json
import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from predictions.models import PredictiveModel
from predictions.services.poll_lookup import newest_known
from predictions.services.team_scores import TeamScores, score_teams_as_of
from stats.models import BettingLine, Game, Poll, PollEntry, PollType
from stats.services.betting_lines import (
    ConsensusLine,
    consensus_of,
    latest_by_provider,
)
from stats.services.ratings import RatingSnapshot, release_before

logger = logging.getLogger(__name__)


class LockInputs:
    """One run's memory of the shared inputs it has read."""

    def __init__(self) -> None:
        """Start with nothing read."""
        self._polls: dict[tuple[int, str], list[Poll]] = {}
        self._poll_ranks: dict[int, dict[int, int]] = {}
        self._releases: dict[tuple[int, str, datetime], RatingSnapshot | None] = {}
        self._lines: dict[tuple[int, datetime], ConsensusLine | None] = {}
        self._scores: dict[tuple[str, int, datetime], TeamScores] = {}

    def poll_in_force(
        self, game: Game, poll_type: PollType, as_of: datetime
    ) -> Poll | None:
        """Return ``poll_lookup.poll_in_force``, reading a season's polls once."""
        key = (game.season_id, str(poll_type))
        if key not in self._polls:
            self._polls[key] = list(
                Poll.objects.filter(season_id=game.season_id, poll_type=poll_type)
            )
        return newest_known(self._polls[key], as_of)

    def poll_ranks(self, poll: Poll) -> dict[int, int]:
        """Return ``{team season id: rank}`` for every entry of ``poll``."""
        if poll.pk not in self._poll_ranks:
            self._poll_ranks[poll.pk] = dict(
                PollEntry.objects.filter(poll=poll).values_list(
                    "team_season_id", "rank"
                )
            )
        return self._poll_ranks[poll.pk]

    def release_before(
        self, season: int, system: str, moment: datetime
    ) -> RatingSnapshot | None:
        """Return ``ratings.release_before``, reading each release once."""
        key = (season, system, moment)
        if key not in self._releases:
            self._releases[key] = release_before(season, system, moment)
        return self._releases[key]

    def load_lines(self, games: Sequence[Game], as_of: datetime) -> None:
        """Read the lines of all ``games`` as of ``as_of`` with one query."""
        wanted = {game.pk for game in games if (game.pk, as_of) not in self._lines}
        if not wanted:
            return
        rows: defaultdict[int, list[BettingLine]] = defaultdict(list)
        for row in BettingLine.objects.filter(
            game_id__in=wanted, fetched_at__lte=as_of
        ).order_by("fetched_at", "pk"):
            rows[row.game_id].append(row)
        for game_id in wanted:
            self._lines[(game_id, as_of)] = consensus_of(
                latest_by_provider(rows[game_id])
            )

    def consensus_line(self, game: Game, as_of: datetime) -> ConsensusLine | None:
        """Return ``betting_lines.consensus_line``, reading a game's lines once."""
        self.load_lines([game], as_of)
        return self._lines[(game.pk, as_of)]

    def team_scores(
        self, model: PredictiveModel, season: int, cutoff: datetime
    ) -> TeamScores:
        """Return ``score_teams_as_of``, once for each distinct recipe."""
        recipe = json.dumps(model.config_snapshot, sort_keys=True)
        key = (recipe, season, cutoff)
        if key not in self._scores:
            self._scores[key] = score_teams_as_of(model, season, cutoff)
        return self._scores[key]
