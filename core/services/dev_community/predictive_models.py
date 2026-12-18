"""Demo predictive models in every state, built through the real services.

Models are made with ``make_predictive`` and ``fork_model``, locked by
``parameters_for`` and ``lock_model``, picked by ``make_pick`` and graded by the
grading queue. The clock is walked back with ``time_machine`` to just before
each week's first kickoff, so a pick is stamped when a real lock sweep would
have made it and a model's ``created_at`` and ``first_locked_at`` fall before the
games it picks. Every pick uses ``score_teams_as_of`` for that moment, so no
information from after the kickoff reaches it (the model-integrity rule).
"""

import logging
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.db import transaction

from accounts.models import User
from core.services.dev_community.box_scores import SYNTHETIC_STAT
from core.services.dev_community.demo_season import (
    MAX_PICK_GAMES,
    MODEL_LEAD,
    PICK_LEAD,
    DemoSeason,
    has_only_synthetic_box_scores,
    played_games,
)
from core.services.dev_community.models_info import (
    DRAFT_NAME,
    LATE_NAME,
    LEDGER_NAME,
    MAIN_NAME,
    MODEL_NAMES,
)
from core.services.dev_community.rankings import RankingSet
from core.services.dev_community.users import AVA, BEN, CLEO
from predictions.models import MissedLock, Pick, PredictiveModel, SeasonProjection
from predictions.services.classify import make_predictive
from predictions.services.fork import fork_model
from predictions.services.grading_queue import grade_game_ids
from predictions.services.lock import lock_model
from predictions.services.lock_sweep import record_missed_locks
from predictions.services.parameters import parameters_for
from predictions.services.picks import make_pick, ranks_in_force
from predictions.services.season_projection import compute_projection
from predictions.services.team_scores import TeamScores, score_teams_as_of
from predictions.services.tracking import tracks_game
from rankings.models import RankingConfig, Visibility
from rankings.services.compute import latest_sync_run_id
from rankings.services.scoring import TeamScore
from stats.models import Game, PollType

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ModelSet:
    """The demo models by role; ``None`` where the warehouse could not support it."""

    main: PredictiveModel | None = None
    fork: PredictiveModel | None = None
    ledger: PredictiveModel | None = None
    late: PredictiveModel | None = None
    draft: PredictiveModel | None = None
    graded_games: int = 0
    all: list[PredictiveModel] = field(default_factory=list)

    @property
    def locked(self) -> list[PredictiveModel]:
        """Return the models that have locked, in the order they were made."""
        return [m for m in self.all if m.first_locked_at is not None]


@contextmanager
def _at(moment: datetime) -> Generator[None]:
    """Run the block with the clock stopped at ``moment``.

    ``time_machine`` is a dev dependency, so it is imported here: the seed
    only runs in the dev and test settings.
    """
    import time_machine  # dev-only dependency, used under the guard

    with time_machine.travel(moment, tick=False):
        yield


def _batches(games: list[Game]) -> list[tuple[datetime, list[Game]]]:
    """Group games by poll week; each group is picked at its first kickoff - 1 day."""
    groups: dict[tuple[str, int], list[Game]] = defaultdict(list)
    for game in games:
        groups[(game.season_type, game.week or 0)].append(game)
    batches = []
    for group in groups.values():
        first = min(g.start_date for g in group if g.start_date is not None)
        batches.append((first - PICK_LEAD, group))
    return sorted(batches, key=lambda batch: batch[0])


def _fill_demo_scores(
    scores: TeamScores, games: list[Game], moment: datetime
) -> TeamScores:
    """Score teams the sample has no history for, from the AP poll in force.

    Only used on the recorded sample, where almost no team has played before
    its kickoff, so a model could never make a pick. The score is a team's AP
    rank at ``moment`` (``(26 - rank) / 25``, 0 unranked): the poll was public
    before kickoff, so nothing from after it reaches the pick. Teams the model
    scored from real box scores keep their score.
    """
    filled = dict(scores.scores)
    for game in games:
        ranks = ranks_in_force(game, PollType.AP, moment)
        for team_season, rank in (
            (game.home_team_season, ranks.home),
            (game.away_team_season, ranks.away),
        ):
            if team_season.team_id in filled:
                continue
            value = (26 - rank) / 25 if rank is not None else 0.0
            filled[team_season.team_id] = TeamScore(
                team_id=team_season.team_id,
                composite=value,
                rank=rank or 0,
                contributions={"demo.ap_rank": value},
            )
    return TeamScores(
        cutoff=scores.cutoff,
        scores=filled,
        available=scores.available,
        unavailable=scores.unavailable,
    )


def _pick_games(
    model: PredictiveModel, season: DemoSeason, games: list[Game], *, demo_fill: bool
) -> int:
    """Make a pick for each game the model tracks, one week at a time.

    Returns the number of picks made. A game that kicks off at or before the
    pick moment, or that the model already picked or missed, is skipped.
    ``demo_fill`` scores teams with no history from the AP poll (the sample).
    """
    run_id = latest_sync_run_id(season.year)
    made = 0
    for moment, batch in _batches(games):
        moment = max(moment, model.created_at + timedelta(hours=1))
        todo = [
            g
            for g in batch
            if g.start_date is not None
            and g.start_date > moment
            and tracks_game(model, g.start_date)
            and not Pick.objects.filter(model=model, game=g).exists()
            and not MissedLock.objects.filter(model=model, game=g).exists()
        ]
        if not todo:
            continue
        with _at(moment):
            # Fit or default the parameters first: they freeze with the lock.
            params = parameters_for(model, season.year)
            lock_model(model)
            scores = score_teams_as_of(model, season.year, moment)
            if demo_fill:
                scores = _fill_demo_scores(scores, todo, moment)
            for game in todo:
                make_pick(model, game, scores, params, now=moment, sync_run_id=run_id)
                made += 1
    return made


def _classify(
    user: User, ranking: RankingConfig | None, name: str, moment: datetime
) -> PredictiveModel | None:
    """Make version 1 of a model at ``moment``, or return the one already made."""
    found = PredictiveModel.objects.filter(owner=user, name=name).first()
    if found is not None:
        return None  # built on an earlier run; its picks are already there
    if ranking is None:
        return None
    with _at(moment):
        model = make_predictive(user, ranking, name=name)
    model.visibility = Visibility.INSTANCE_PUBLIC
    model.save(update_fields=["visibility"])
    return model


def _main_model(
    users: dict[str, User],
    rankings: RankingSet,
    season: DemoSeason,
    games: list[Game],
    demo_fill: bool,
) -> tuple[PredictiveModel | None, PredictiveModel | None]:
    """Make the pre-season locked model and its v2 fork, both picked."""
    model = _classify(
        users[AVA], rankings.model_recipe, MAIN_NAME, season.first_kickoff - MODEL_LEAD
    )
    if model is None:
        return None, None
    model.description = "Scores teams on yards and takeaways, locked before kickoff."
    model.save(update_fields=["description"])
    _pick_games(model, season, games, demo_fill=demo_fill)
    fork = None
    if len(games) >= 4:
        forked_at = games[len(games) // 2].start_date
        if forked_at is not None:
            with _at(forked_at - timedelta(days=3)):
                fork = fork_model(
                    users[AVA],
                    model,
                    description="Version 2: a bigger home-field edge.",
                    hfa_points=3.5,
                )
            _pick_games(fork, season, games, demo_fill=demo_fill)
    return model, fork


def _late_model(
    users: dict[str, User],
    season: DemoSeason,
    games: list[Game],
    demo_fill: bool,
) -> PredictiveModel | None:
    """Make a model that missed its first lock windows, then locked later."""
    ranking = RankingConfig.objects.filter(
        owner=users[CLEO], title="Wins and grit"
    ).first()
    model = _classify(
        users[CLEO], ranking, LATE_NAME, season.first_kickoff - MODEL_LEAD
    )
    if model is None or len(games) < 3:
        return model
    third = games[2].start_date
    if third is not None:
        # The sweep ran only now, so the first games' windows closed unpicked.
        record_missed_locks(model, third - PICK_LEAD)
        _pick_games(model, season, games, demo_fill=demo_fill)
    return model


def _draft_model(
    users: dict[str, User],
) -> PredictiveModel | None:
    """Make an unlocked draft from Ben's multi-step ranking."""
    ranking = RankingConfig.objects.filter(
        owner=users[BEN], title="Offense then defense"
    ).first()
    found = PredictiveModel.objects.filter(owner=users[BEN], name=DRAFT_NAME).first()
    if found is not None or ranking is None:
        return None
    return make_predictive(users[BEN], ranking, name=DRAFT_NAME, hfa_points=2.0)


def _projection(model: PredictiveModel, season: DemoSeason, games: list[Game]) -> None:
    """Store a season simulation for ``model``, using games before mid-season."""
    if len(games) < 2:
        return
    middle = games[len(games) // 2].start_date
    if middle is None:
        return
    try:
        compute_projection(model, season.year, as_of=middle - PICK_LEAD, runs=500)
    except Exception:
        # A thin warehouse can leave nothing to simulate; the rest still seeds.
        logger.exception("Season simulation skipped for %s", model.slug)


def seed_models(
    users: dict[str, User], rankings: RankingSet, season: DemoSeason
) -> ModelSet:
    """Create the demo models, picks and grades; return them by role."""
    out = ModelSet()
    games = [
        g
        for g in played_games(season)
        if g.start_date is not None and g.start_date > season.first_kickoff - PICK_LEAD
    ][:MAX_PICK_GAMES]
    demo_fill = has_only_synthetic_box_scores(season, SYNTHETIC_STAT)
    with transaction.atomic():
        out.main, out.fork = _main_model(users, rankings, season, games, demo_fill)
        ledger_ranking = rankings.points_recipe
        out.ledger = _classify(
            users[AVA], ledger_ranking, LEDGER_NAME, season.first_kickoff - MODEL_LEAD
        )
        if out.ledger is not None:
            _pick_games(out.ledger, season, games, demo_fill=demo_fill)
        out.late = _late_model(users, season, games, demo_fill)
        out.draft = _draft_model(users)
    out.all = list(
        PredictiveModel.objects.filter(name__in=MODEL_NAMES).order_by(
            "created_at", "pk"
        )
    )
    by_key = {(m.name, m.version): m for m in out.all}
    out.main = by_key.get((MAIN_NAME, 1))
    out.fork = by_key.get((MAIN_NAME, 2))
    out.ledger = by_key.get((LEDGER_NAME, 1))
    out.late = by_key.get((LATE_NAME, 1))
    out.draft = by_key.get((DRAFT_NAME, 1))
    out.graded_games = len(grade_game_ids([g.pk for g in games]))
    if (
        out.main is not None
        and not SeasonProjection.objects.filter(
            model=out.main, season_id=season.year
        ).exists()
    ):
        _projection(out.main, season, games)
    return out
