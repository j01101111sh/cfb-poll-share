"""Vegas and poll baselines, and grading a model against them (E9-04).

Raw accuracy flatters a model that picks many lopsided games, so every
comparison runs on the *matched subset*: only games where both the model and
the baseline made a pick. Each comparison reports its own ``n``.

Baseline rules (no lookahead, ADR 0005):

- **Vegas**: the consensus favorite from the line as it stood at lock time. A
  pick'em (spread 0) or a missing line is no pick.
- **AP and CFP**: the higher-ranked team in the latest poll known before
  kickoff. Ranked beats unranked; two unranked teams is no pick. A poll is
  "known" at ``first_seen_at`` for live picks and at ``available_from`` for
  backfills. A poll for a later week than the game is never used.
- **CFP** only applies in weeks that have a CFP ranking: the poll must be for
  the game's own season type and week, with no carry-forward from earlier weeks.
"""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from predictions.services.metrics import (
    GradedPick,
    MetricResult,
    RecordResult,
    straight_up_accuracy,
)
from stats.models import Game, Poll, PollEntry, PollType, SeasonType
from stats.services.betting_lines import Favorite, consensus_line

logger = logging.getLogger(__name__)

# Regular season comes before postseason when ordering polls.
_SEASON_TYPE_ORDER = {SeasonType.REGULAR.value: 0, SeasonType.POSTSEASON.value: 1}


class Baseline(StrEnum):
    """The baselines a model is graded against."""

    VEGAS = "vegas"
    AP = "ap"
    CFP = "cfp"


class PollTiming(StrEnum):
    """Which timestamp says when a poll became known."""

    LIVE = "live"  # Poll.first_seen_at: when our sync first stored it
    BACKFILL = "backfill"  # Poll.available_from: earliest kickoff of the poll's week


def vegas_baseline_pick(game: Game, lock_at: datetime) -> bool | None:
    """Return True if the Vegas favorite at ``lock_at`` is home, False if away.

    Returns None (no pick) for a pick'em, a missing spread or no line at all.
    """
    line = consensus_line(game, lock_at)
    if line is None:
        return None
    match line.favorite:
        case Favorite.HOME:
            return True
        case Favorite.AWAY:
            return False
        case None:
            return None


def _poll_known_at(poll: Poll, timing: PollTiming) -> datetime | None:
    """Return when ``poll`` became known under ``timing`` (None if unknown)."""
    if timing is PollTiming.LIVE:
        return poll.first_seen_at
    return poll.available_from


def _poll_key(poll: Poll) -> tuple[int, int]:
    """Return a sortable (season type, week) key for ``poll``."""
    return (_SEASON_TYPE_ORDER.get(poll.season_type, 0), poll.week)


def latest_poll_before_kickoff(
    game: Game,
    poll_type: PollType,
    as_of: datetime,
    timing: PollTiming = PollTiming.LIVE,
) -> Poll | None:
    """Return the newest ``poll_type`` poll known before the game kicks off.

    The cut-off is the earlier of ``as_of`` and kickoff, so a poll released
    after kickoff is never returned. Polls for a later week than the game are
    excluded. CFP polls must be for the game's own week.
    """
    if game.start_date is None:
        return None
    cutoff = min(as_of, game.start_date)
    game_key = (_SEASON_TYPE_ORDER.get(game.season_type, 0), game.week)
    candidates: list[Poll] = []
    for poll in Poll.objects.filter(season_id=game.season_id, poll_type=poll_type):
        known_at = _poll_known_at(poll, timing)
        if known_at is None or known_at > cutoff:
            continue
        key = _poll_key(poll)
        if key > game_key:
            continue
        if poll_type == PollType.CFP and key != game_key:
            continue
        candidates.append(poll)
    return max(candidates, key=_poll_key, default=None)


def poll_baseline_pick(
    game: Game,
    poll_type: PollType,
    as_of: datetime,
    timing: PollTiming = PollTiming.LIVE,
) -> bool | None:
    """Return True if the poll favors the home team, False for away, else None.

    The higher-ranked team wins; ranked beats unranked; two unranked teams (or
    no usable poll) is no pick.
    """
    poll = latest_poll_before_kickoff(game, poll_type, as_of, timing)
    if poll is None:
        return None
    ranks: dict[int, int] = dict(
        PollEntry.objects.filter(
            poll=poll,
            team_season_id__in=[game.home_team_season_id, game.away_team_season_id],
        ).values_list("team_season_id", "rank")
    )
    home = ranks.get(game.home_team_season_id)
    away = ranks.get(game.away_team_season_id)
    if home is None and away is None:
        return None
    if away is None:
        return True
    if home is None:
        return False
    if home == away:  # cannot happen in a real poll; refuse to guess
        return None
    return home < away


def baseline_pick(
    baseline: Baseline,
    game: Game,
    lock_at: datetime,
    timing: PollTiming = PollTiming.LIVE,
) -> bool | None:
    """Return ``baseline``'s pick for ``game`` (True = home), or None for no pick.

    Vegas reads the line as of ``lock_at``. Polls are cut off at the earlier
    of ``lock_at`` and kickoff.
    """
    if baseline is Baseline.VEGAS:
        return vegas_baseline_pick(game, lock_at)
    poll_type = PollType.AP if baseline is Baseline.AP else PollType.CFP
    return poll_baseline_pick(game, poll_type, lock_at, timing)


@dataclass(frozen=True, slots=True)
class BaselineComparison:
    """A model against one baseline on the games both picked.

    ``n`` is the matched-subset size. ``model_vs_baseline`` counts only games
    where the two disagreed: wins are games the model was right.
    """

    baseline: Baseline
    n: int
    model_accuracy: MetricResult
    baseline_accuracy: MetricResult
    model_vs_baseline: RecordResult


def compare_to_baseline(
    baseline: Baseline,
    pairs: Iterable[tuple[GradedPick, bool | None]],
) -> BaselineComparison:
    """Grade a model against ``baseline`` on the matched subset.

    ``pairs`` holds each graded model pick with the baseline's pick for the
    same game (True = home, None = the baseline made no pick). Games where the
    baseline made no pick are left out of both sides.
    """
    model_picks: list[GradedPick] = []
    baseline_picks: list[GradedPick] = []
    wins = losses = 0
    for pick, base_home in pairs:
        if base_home is None:
            continue
        model_picks.append(pick)
        baseline_picks.append(replace(pick, pick_home=base_home))
        if pick.pick_home != base_home:
            if pick.correct:
                wins += 1
            else:
                losses += 1
    return BaselineComparison(
        baseline=baseline,
        n=len(model_picks),
        model_accuracy=straight_up_accuracy(model_picks),
        baseline_accuracy=straight_up_accuracy(baseline_picks),
        model_vs_baseline=RecordResult(wins=wins, losses=losses),
    )


@dataclass(frozen=True, slots=True)
class GradedGame:
    """A graded model pick with the game and the time it locked."""

    game: Game
    pick: GradedPick
    lock_at: datetime


def grade_against_baselines(
    graded: Sequence[GradedGame],
    baselines: Iterable[Baseline] = (Baseline.VEGAS, Baseline.AP, Baseline.CFP),
    timing: PollTiming = PollTiming.LIVE,
) -> dict[Baseline, BaselineComparison]:
    """Compare a model's graded games with each baseline on its matched subset."""
    results: dict[Baseline, BaselineComparison] = {}
    for baseline in baselines:
        pairs = [
            (g.pick, baseline_pick(baseline, g.game, g.lock_at, timing)) for g in graded
        ]
        results[baseline] = compare_to_baseline(baseline, pairs)
    return results
