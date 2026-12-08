"""Generate picks for upcoming games from a model's frozen recipe.

For each game that has not kicked off, both teams are scored from games played
before *now* (``team_scores``), the margin and win probability come from ADR
0006 (``margin``), and the pick records everything it saw: the scores, the
consensus line, the AP and CFP ranks and the data version. Nothing is looked
up again afterwards, so later syncs cannot change a pick.

A team that cannot be scored (no earlier games, or too little data) gives a
``no_pick`` row with a reason. A guess is never made instead.

Creating a pick is what locks it, so a pick is only made inside the game's lock
window (``lock_window``) and the window is rechecked inside the transaction
that writes the pick. ``lock_sweep`` drives this on a schedule. Generating
picks is a system action, not an edit to the model, so it takes no user.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from predictions.models import (
    AuditEventKind,
    MissedLock,
    NoPickReason,
    Pick,
    PickStatus,
    PredictiveModel,
    TeamScoreSnapshot,
)
from predictions.services.audit import record_event
from predictions.services.lock import lock_model
from predictions.services.lock_window import lock_deadline
from predictions.services.margin import MarginParameters, forecast, home_advantage
from predictions.services.parameters import parameters_for
from predictions.services.team_scores import TeamScores, score_teams_as_of
from predictions.services.tracking import tracks_game
from rankings.services.compute import latest_sync_run_id
from stats.models import Game, Poll, PollEntry, PollType, SeasonType, TeamSeason
from stats.services.betting_lines import consensus_line, favorite_for

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PickRunSummary:
    """What one run did."""

    picks: int
    no_picks: int


@dataclass(frozen=True, slots=True)
class PollRanks:
    """The poll in force for one poll type and the two teams' ranks in it."""

    poll: Poll | None
    home: int | None
    away: int | None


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


def ranks_in_force(game: Game, poll_type: PollType, as_of: datetime) -> PollRanks:
    """Return the poll in force and each team's rank in it (None if unranked)."""
    poll = poll_in_force(game, poll_type, as_of)
    if poll is None:
        return PollRanks(None, None, None)
    ranks = dict(
        PollEntry.objects.filter(
            poll=poll,
            team_season_id__in=(game.home_team_season_id, game.away_team_season_id),
        ).values_list("team_season_id", "rank")
    )
    return PollRanks(
        poll, ranks.get(game.home_team_season_id), ranks.get(game.away_team_season_id)
    )


def _snapshot(
    model: PredictiveModel,
    game: Game,
    team_season: TeamSeason,
    scores: TeamScores,
    sync_run_id: int | None,
    lock_number: int,
) -> TeamScoreSnapshot:
    """Store one team's score (or its absence) for ``game``."""
    team_score = scores.scores.get(team_season.team_id)
    components: dict[str, object] = {
        "unavailable": list(scores.unavailable),
        "available": list(scores.available),
    }
    if team_score is not None:
        components["contributions"] = dict(team_score.contributions)
        components["imputed"] = list(team_score.imputed)
    return TeamScoreSnapshot.objects.create(
        model=model,
        game=game,
        team_season=team_season,
        score=team_score.composite if team_score is not None else None,
        components=components,
        cutoff=scores.cutoff,
        lock_number=lock_number,
        sync_run_id=sync_run_id,
    )


def _reason(home_scored: bool, away_scored: bool) -> NoPickReason:
    """Return why a game has no pick, given which teams could be scored."""
    if not home_scored and not away_scored:
        return NoPickReason.BOTH_UNSCORED
    return NoPickReason.AWAY_UNSCORED if home_scored else NoPickReason.HOME_UNSCORED


def make_pick(
    model: PredictiveModel,
    game: Game,
    scores: TeamScores,
    params: MarginParameters,
    *,
    now: datetime,
    sync_run_id: int | None,
) -> Pick:
    """Create the snapshots and the pick (or no_pick) for one game."""
    # Earlier picks for this game were voided (E8-06); this is its next lock.
    lock_number = Pick.objects.filter(model=model, game=game).count() + 1
    pick = _create_pick(model, game, scores, params, now, sync_run_id, lock_number)
    if lock_number > 1:
        record_event(
            model,
            AuditEventKind.RELOCKED,
            game=game,
            pick=pick,
            detail={"lock_number": lock_number},
        )
    return pick


def _create_pick(
    model: PredictiveModel,
    game: Game,
    scores: TeamScores,
    params: MarginParameters,
    now: datetime,
    sync_run_id: int | None,
    lock_number: int,
) -> Pick:
    """Create the snapshots and the pick (or no_pick) for one lock of a game."""
    home_snap = _snapshot(
        model, game, game.home_team_season, scores, sync_run_id, lock_number
    )
    away_snap = _snapshot(
        model, game, game.away_team_season, scores, sync_run_id, lock_number
    )
    hfa = home_advantage(params, neutral_site=game.neutral_site)
    fields: dict[str, object] = {
        "hfa_applied": hfa,
        "k": params.k,
        "sigma": params.sigma,
        "params_fitted": params.fitted,
        "sync_run_id": sync_run_id,
        "locked_deadline": lock_deadline(game),
    }
    line = consensus_line(game, now)
    if line is not None:
        spread: Decimal | None = line.spread
        favorite = favorite_for(spread)
        fields.update(
            line_spread=spread,
            line_favorite=favorite.value if favorite is not None else "",
            line_provider=(
                "consensus"
                if line.source.value == "provider"
                else f"median:{line.providers}"
            ),
            line_fetched_at=line.fetched_at,
        )
    for poll_type, prefix in ((PollType.AP, "ap"), (PollType.CFP, "cfp")):
        ranks = ranks_in_force(game, poll_type, now)
        fields.update(
            {
                f"{prefix}_poll": ranks.poll,
                f"home_{prefix}_rank": ranks.home,
                f"away_{prefix}_rank": ranks.away,
            }
        )
    if home_snap.score is None or away_snap.score is None:
        return Pick.objects.create(
            model=model,
            game=game,
            status=PickStatus.NO_PICK,
            no_pick_reason=_reason(
                home_snap.score is not None, away_snap.score is not None
            ),
            home_snapshot=home_snap,
            away_snapshot=away_snap,
            **fields,
        )
    result = forecast(
        params, home_snap.score, away_snap.score, neutral_site=game.neutral_site
    )
    return Pick.objects.create(
        model=model,
        game=game,
        status=PickStatus.PICK,
        margin=result.margin,
        pick_home=result.pick_home,
        home_win_probability=result.home_win_probability,
        toss_up=result.toss_up,
        home_snapshot=home_snap,
        away_snapshot=away_snap,
        **fields,
    )


def eligible_games(
    model: PredictiveModel, now: datetime, before: datetime | None = None
) -> list[Game]:
    """Return games ``model`` should pick that it has not picked yet.

    A game qualifies when its lock window is still open at ``now`` (its
    deadline, normally the kickoff, is after ``now``), it is not finished or
    cancelled, it kicks off after the model was created (``tracks_game``), and
    no lock was missed for it. ``before`` keeps only games whose deadline falls
    on or before it, which is how a sweep limits itself to the lock window.
    """
    # A deadline is never later than the kickoff, so ``start_date > now`` is a
    # safe filter in SQL; the exact deadline is checked below.
    games = (
        Game.objects.filter(
            start_date__gt=now,
            completed=False,
            cancelled=False,
            missing_from_feed=False,
        )
        # A voided pick no longer counts: the game is picked again (E8-06).
        .exclude(
            pk__in=Pick.objects.filter(model=model, voided_at__isnull=True).values(
                "game_id"
            )
        )
        .exclude(pk__in=MissedLock.objects.filter(model=model).values("game_id"))
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "cfbd_id")
    )
    if before is not None:
        # A game with no kickoff time can have a deadline up to a day earlier.
        games = games.filter(start_date__lte=before + timedelta(days=1))
    eligible: list[Game] = []
    for game in games:
        deadline = lock_deadline(game)
        if deadline is None or game.start_date is None or deadline <= now:
            continue
        if before is not None and deadline > before:
            continue
        if tracks_game(model, game.start_date):
            eligible.append(game)
    return eligible


def _still_lockable(
    model: PredictiveModel, game: Game, clock: Callable[[], datetime]
) -> Game | None:
    """Lock the game's row and return it fresh, or None if it can no longer be picked.

    Called inside the transaction that writes the pick. It reads the game
    again, because a sync may have moved or cancelled it since the sweep
    looked, and checks the clock last so a slow run cannot slip past the
    deadline. A concurrent run holding the row makes this wait, then see the
    pick it made.
    """
    fresh = (
        Game.objects.select_for_update(of=("self",))
        .select_related("home_team_season__team", "away_team_season__team")
        .get(pk=game.pk)
    )
    if fresh.completed or fresh.cancelled or fresh.missing_from_feed:
        return None
    if Pick.objects.filter(model=model, game=fresh, voided_at__isnull=True).exists():
        return None
    if MissedLock.objects.filter(model=model, game=fresh).exists():
        return None
    deadline = lock_deadline(fresh)
    if deadline is None or not clock() < deadline:
        return None
    return fresh


def generate_picks(
    model: PredictiveModel,
    *,
    now: datetime | None = None,
    before: datetime | None = None,
    clock: Callable[[], datetime] | None = None,
) -> PickRunSummary:
    """Make a pick for every game ``model`` tracks and has not picked.

    ``now`` is the moment whose data the picks use; it defaults to the current
    time. Games are scored per season with one data load each. Running again
    only fills in games that have no pick yet, so it is safe to repeat.

    Each pick is written in its own transaction that rereads the game and
    checks ``clock()`` is still before the deadline, so a pick is never created
    or changed after kickoff even if scoring was slow. ``clock`` defaults to
    ``now``; the sweep passes the real clock.
    """
    moment = now or timezone.now()
    recheck = clock if clock is not None else (lambda: moment)
    games = eligible_games(model, moment, before)
    made = no_picks = skipped = 0
    by_season: dict[int, list[Game]] = {}
    for game in games:
        by_season.setdefault(game.season_id, []).append(game)
    for season, season_games in by_season.items():
        params = parameters_for(model, season)
        # The parameters are stored; from here on the model is frozen.
        lock_model(model)
        scores = score_teams_as_of(model, season, moment)
        run_id = latest_sync_run_id(season)
        for game in season_games:
            try:
                with transaction.atomic():
                    fresh = _still_lockable(model, game, recheck)
                    if fresh is None:
                        skipped += 1
                        logger.info("Game %s is no longer lockable", game.pk)
                        continue
                    pick = make_pick(
                        model, fresh, scores, params, now=moment, sync_run_id=run_id
                    )
            except IntegrityError:
                # A concurrent run made this pick first.
                logger.info("Pick for game %s already made", game.pk)
                continue
            if pick.status == PickStatus.PICK:
                made += 1
            else:
                no_picks += 1
    logger.info(
        "Model %s: %d picks, %d no_picks, %d skipped for %d games",
        model.pk,
        made,
        no_picks,
        skipped,
        len(games),
    )
    return PickRunSummary(picks=made, no_picks=no_picks)
