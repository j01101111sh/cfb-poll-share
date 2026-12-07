"""Generate picks for upcoming games from a model's frozen recipe.

For each game that has not kicked off, both teams are scored from games played
before *now* (``team_scores``), the margin and win probability come from ADR
0006 (``margin``), and the pick records everything it saw: the scores, the
consensus line, the AP and CFP ranks and the data version. Nothing is looked
up again afterwards, so later syncs cannot change a pick.

A team that cannot be scored (no earlier games, or too little data) gives a
``no_pick`` row with a reason. A guess is never made instead.

This module only creates picks. Locking before kickoff is E8-05/E8-06, and
generating picks is a system action, not an edit to the model, so it takes no
user.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from predictions.models import (
    NoPickReason,
    Pick,
    PickStatus,
    PredictiveModel,
    TeamScoreSnapshot,
)
from predictions.services.lock import lock_model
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
    home_snap = _snapshot(model, game, game.home_team_season, scores, sync_run_id)
    away_snap = _snapshot(model, game, game.away_team_season, scores, sync_run_id)
    hfa = home_advantage(params, neutral_site=game.neutral_site)
    fields: dict[str, object] = {
        "hfa_applied": hfa,
        "k": params.k,
        "sigma": params.sigma,
        "params_fitted": params.fitted,
        "sync_run_id": sync_run_id,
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

    A game qualifies when it has a kickoff after ``now`` (so after the
    cutoff), is not finished or cancelled, and kicks off after the model was
    created (``tracks_game``). ``before`` caps how far ahead to look.
    """
    games = (
        Game.objects.filter(
            start_date__gt=now, completed=False, cancelled=False, picks__isnull=True
        )
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "cfbd_id")
    )
    if before is not None:
        games = games.filter(start_date__lte=before)
    return [
        game
        for game in games
        if game.start_date is not None and tracks_game(model, game.start_date)
    ]


def generate_picks(
    model: PredictiveModel,
    *,
    now: datetime | None = None,
    before: datetime | None = None,
) -> PickRunSummary:
    """Make a pick for every game ``model`` tracks and has not picked.

    ``now`` is the moment whose data the picks use; it defaults to the current
    time. Games are scored per season with one data load each. Running again
    only fills in games that have no pick yet, so it is safe to repeat.
    """
    moment = now or timezone.now()
    games = eligible_games(model, moment, before)
    made = no_picks = 0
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
                    pick = make_pick(
                        model, game, scores, params, now=moment, sync_run_id=run_id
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
        "Model %s: %d picks, %d no_picks for %d games",
        model.pk,
        made,
        no_picks,
        len(games),
    )
    return PickRunSummary(picks=made, no_picks=no_picks)
