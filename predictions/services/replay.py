"""Replay a recorded season on a fake clock and prove the pipeline held (E9-07).

Real games are months away, so the lock-and-grade pipeline is exercised on a
season that already happened. The season is loaded from recorded CFBD responses
(``stats.services.seed_dev_data``). Then, in the database, every finished game
is turned back into a scheduled one, and the clock is walked through the season:

1. A model is made, a week before the first kickoff.
2. At each moment a game's lock window opens, the lock sweep runs.
3. A few hours after each kickoff the game's result (and box score) is put back
   and grading runs, exactly as a finished sync would trigger it.

Then the run is audited. Every graded pick must have locked before its kickoff,
no pick or frozen model field may have changed after locking, and grading again
must change nothing. The caller can also compare ``ReplayReport.digest`` between
two runs: the same data must give the same grades.

Everything is read from the database and the clock is faked, so a replay makes
no CFBD calls and no network requests. It rewrites game rows, so it is only for
a dev or test database (the command checks).
"""

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final

import time_machine
from django.core.cache import cache
from django.db.models import DateTimeField, F, OuterRef, Subquery

from accounts.models import User
from predictions.models import (
    GradedScore,
    GradeResult,
    MissedLock,
    Pick,
    PredictiveModel,
)
from predictions.services.classify import make_predictive
from predictions.services.grading_queue import games_needing_grading, grade_games
from predictions.services.lock_sweep import run_lock_sweep
from predictions.services.lock_window import lock_deadline, lock_lead
from rankings.models import RankingComponent, RankingConfig
from stats.models import BettingLine, Game, Poll, StatDefinition, TeamGameStat

logger = logging.getLogger(__name__)

# A game's result is put back this long after kickoff, as a sync would find it.
FINAL_DELAY: Final = timedelta(hours=4)
# The model is made this long before the first kickoff, so it tracks every game.
MODEL_LEAD: Final = timedelta(days=7)
# A line is taken to have been fetched this long before its game's kickoff.
LINE_LEAD: Final = timedelta(days=1)

REPLAY_USERNAME: Final = "replay-harness"
# Box-score stats only: a model can use nothing else at a past cutoff.
REPLAY_RECIPE: Final = (
    ("team.total_yards", Decimal(1)),
    ("team.turnovers_lost", Decimal(1)),
)

_PICK_FIELDS: Final = (
    "status",
    "no_pick_reason",
    "margin",
    "pick_home",
    "home_win_probability",
    "toss_up",
    "hfa_applied",
    "k",
    "sigma",
    "params_fitted",
    "line_spread",
    "line_favorite",
    "line_provider",
    "line_fetched_at",
    "home_ap_rank",
    "away_ap_rank",
    "home_cfp_rank",
    "away_cfp_rank",
    "baseline_calls",
    "created_at",
    "home_snapshot__score",
    "away_snapshot__score",
    "home_snapshot__cutoff",
    "away_snapshot__cutoff",
)
_GRADE_FIELDS: Final = (
    "exclusion_reason",
    "score_hash",
    "home_points",
    "away_points",
    "actual_margin",
    "su_correct",
    "abs_margin_error",
    "brier",
    "log_loss",
    "close_game",
    "vegas_favorite_home",
    "vegas_favorite_won",
    "agreed_with_vegas",
    "ap_pick_home",
    "ap_pick_won",
    "cfp_pick_home",
    "cfp_pick_won",
    "baseline_won",
)
_MODEL_FROZEN: Final = (
    "config_snapshot",
    "config_hash",
    "hfa_points",
    "k",
    "sigma",
    "params_fitted",
    "first_locked_at",
)


class ReplayError(Exception):
    """The season cannot be replayed (no games, or it was replayed before)."""


class ReplayIntegrityError(Exception):
    """The replay found a pick, lock or grade that breaks a rule."""

    def __init__(self, violations: list[str]) -> None:
        """Keep every violation; the message lists the first few."""
        self.violations = violations
        shown = "; ".join(violations[:5])
        extra = f" (+{len(violations) - 5} more)" if len(violations) > 5 else ""
        super().__init__(f"{len(violations)} violation(s): {shown}{extra}")


@dataclass(frozen=True, slots=True)
class ReplayReport:
    """What a replay did. ``digest`` is the same for two identical runs."""

    season: int
    games: int
    weeks: int
    sweeps: int
    picks: int
    no_picks: int
    missed_locks: int
    graded_games: int
    grade_results: int
    first_event: datetime
    last_event: datetime
    digest: str


@dataclass(slots=True)
class _Hidden:
    """A finished game's result, held back until the clock reaches its end."""

    week: int
    completed: bool
    home_points: int | None
    away_points: int | None
    stats: list[TeamGameStat] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Event:
    """One step of the walk: a lock sweep, or a set of games becoming final."""

    at: datetime
    # Sweeps sort before results at the same instant: a pick never sees a result.
    kind: int
    game_ids: tuple[int, ...] = ()


_SWEEP: Final = 0
_FINAL: Final = 1


def _replay_user() -> User:
    """Return the account that owns the replay's ranking and model.

    It has no usable password, so nobody can sign in as it.
    """
    user, created = User.objects.get_or_create(username=REPLAY_USERNAME)
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def _make_model(season: int, owner: User) -> PredictiveModel:
    """Create a ranking from ``REPLAY_RECIPE`` and a predictive model from it."""
    stats = StatDefinition.objects.in_bulk(
        [key for key, _ in REPLAY_RECIPE], field_name="key"
    )
    missing = sorted({key for key, _ in REPLAY_RECIPE} - stats.keys())
    if missing:
        raise ReplayError(f"Stat definitions are not seeded: {missing}")
    config = RankingConfig.objects.create(
        owner=owner, title=f"Replay {season}", season_id=season
    )
    for key, weight in REPLAY_RECIPE:
        RankingComponent.objects.create(config=config, stat=stats[key], weight=weight)
    config.refresh_from_db()
    return make_predictive(owner, config, name=f"Replay {season}")


def _backdate_inputs(season: int) -> None:
    """Pin polls and lines to when they could have been known, not when seeded.

    The seed stamps every poll and line with the moment it ran. A replay reads
    them as of each pick, so they are moved back: a poll to the first kickoff of
    its week (``available_from``, ADR 0005) and a line to a day before its game.
    CFBD gives no fetch time, so the line time is an assumption of the harness.
    """
    first_kickoff = (
        Game.objects.filter(season_id=season, start_date__isnull=False)
        .order_by("start_date")
        .values_list("start_date", flat=True)
        .first()
    )
    polls = Poll.objects.filter(season_id=season)
    polls.filter(available_from__isnull=False).update(first_seen_at=F("available_from"))
    polls.filter(available_from__isnull=True).update(first_seen_at=first_kickoff)
    kickoff = Subquery(
        Game.objects.filter(pk=OuterRef("game_id")).values("start_date")[:1],
        output_field=DateTimeField(),
    )
    BettingLine.objects.filter(
        game__season_id=season, game__start_date__isnull=False
    ).update(fetched_at=kickoff - LINE_LEAD)


def _hide_results(season: int) -> dict[int, _Hidden]:
    """Turn finished games back into scheduled ones; return what was held back.

    Cancelled games and games with no kickoff stay as they are: they never
    produce a result. A game's box score goes with its result.
    """
    finished = list(
        Game.objects.filter(
            season_id=season,
            completed=True,
            cancelled=False,
            start_date__isnull=False,
            home_points__isnull=False,
            away_points__isnull=False,
        ).values_list("pk", "week", "home_points", "away_points")
    )
    hidden: dict[int, _Hidden] = {
        pk: _Hidden(week=week, completed=True, home_points=home, away_points=away)
        for pk, week, home, away in finished
    }
    ids = list(hidden)
    rows = TeamGameStat.objects.filter(game_id__in=ids).values_list(
        "game_id", "team_season_id", "stat_definition_id", "value"
    )
    for game_id, team_season_id, stat_id, value in rows.iterator(chunk_size=5000):
        hidden[game_id].stats.append(
            TeamGameStat(
                game_id=game_id,
                team_season_id=team_season_id,
                stat_definition_id=stat_id,
                value=value,
            )
        )
    TeamGameStat.objects.filter(game_id__in=ids).delete()
    Game.objects.filter(pk__in=ids).update(
        completed=False, home_points=None, away_points=None
    )
    return hidden


def _restore(hidden: dict[int, _Hidden], game_ids: tuple[int, ...]) -> None:
    """Put the results and box scores of ``game_ids`` back, as a sync would."""
    stats: list[TeamGameStat] = []
    for game_id in game_ids:
        held = hidden[game_id]
        Game.objects.filter(pk=game_id).update(
            completed=held.completed,
            home_points=held.home_points,
            away_points=held.away_points,
        )
        stats.extend(held.stats)
    TeamGameStat.objects.bulk_create(stats, batch_size=2000)


def _events(season: int, hidden: dict[int, _Hidden]) -> list[_Event]:
    """Return every sweep and result moment of the season, in order."""
    lead = lock_lead()
    sweeps: set[datetime] = set()
    finals: defaultdict[datetime, list[int]] = defaultdict(list)
    games = Game.objects.filter(
        season_id=season, cancelled=False, start_date__isnull=False
    ).order_by("start_date", "cfbd_id")
    for game in games:
        deadline = lock_deadline(game)
        if deadline is None or game.start_date is None:
            continue
        sweeps.add(deadline - lead)
        if game.pk in hidden:
            finals[game.start_date + FINAL_DELAY].append(game.pk)
    events = [_Event(at=at, kind=_SWEEP) for at in sweeps]
    events += [
        _Event(at=at, kind=_FINAL, game_ids=tuple(ids)) for at, ids in finals.items()
    ]
    return sorted(events, key=lambda e: (e.at, e.kind, e.game_ids))


def _fingerprint(model: PredictiveModel) -> tuple[dict[int, str], str]:
    """Return each pick's fingerprint and the model's frozen fields, or "" if unlocked.

    Before its first pick a model may still change, so it has nothing to hold
    to yet.
    """
    picks: dict[int, str] = {
        row["id"]: _canonical(row)
        for row in Pick.objects.filter(model=model).values("id", *_PICK_FIELDS)
    }
    frozen = PredictiveModel.objects.filter(pk=model.pk).values(*_MODEL_FROZEN).get()
    return picks, (_canonical(frozen) if frozen["first_locked_at"] else "")


def _canonical(value: object) -> str:
    """Return a stable JSON string of ``value`` (dates and decimals as text)."""
    return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))


def _compute_digest(model: PredictiveModel) -> str:
    """Return a SHA-256 over every pick, grade and missed lock, by game id.

    Row ids and wall-clock times are left out except the fake-clock times, so
    two runs of the same season give the same digest.
    """
    picks = list(
        Pick.objects.filter(model=model)
        .order_by("game__cfbd_id")
        .values("game__cfbd_id", *_PICK_FIELDS)
    )
    grades = list(
        GradeResult.objects.filter(model=model)
        .order_by("game__cfbd_id")
        .values("game__cfbd_id", *_GRADE_FIELDS)
    )
    missed = list(
        MissedLock.objects.filter(model=model)
        .order_by("game__cfbd_id")
        .values("game__cfbd_id", "deadline")
    )
    payload = _canonical({"picks": picks, "grades": grades, "missed": missed})
    return hashlib.sha256(payload.encode()).hexdigest()


def audit(model: PredictiveModel) -> list[str]:
    """Return every broken rule among ``model``'s picks and grades.

    - A pick locked at or after its game's deadline (kickoff).
    - A pick whose data cutoff is after the pick was made.
    - A grade for a pick on a game that is not final, or with no ledger row.
    """
    violations: list[str] = []
    picks = Pick.objects.filter(model=model).select_related(
        "game", "home_snapshot", "away_snapshot"
    )
    for pick in picks:
        deadline = lock_deadline(pick.game)
        if deadline is None or pick.created_at >= deadline:
            violations.append(
                f"pick {pick.pk} (game {pick.game.cfbd_id}) locked at "
                f"{pick.created_at.isoformat()}, not before {deadline}"
            )
        for snapshot in (pick.home_snapshot, pick.away_snapshot):
            if snapshot.cutoff > pick.created_at:
                violations.append(
                    f"pick {pick.pk} used data cut off at "
                    f"{snapshot.cutoff.isoformat()}, after it was made"
                )
    graded = GradeResult.objects.filter(model=model).select_related("game", "pick")
    ledger = set(GradedScore.objects.values_list("game_id", flat=True))
    for result in graded:
        if not result.game.completed:
            violations.append(f"game {result.game.cfbd_id} graded before it was final")
        if result.game_id not in ledger:
            violations.append(f"game {result.game.cfbd_id} graded with no ledger row")
    return violations


def _check_start(season: int) -> None:
    """Raise ``ReplayError`` if the season has no games or was graded before."""
    if not Game.objects.filter(season_id=season, start_date__isnull=False).exists():
        raise ReplayError(f"No dated games for season {season}; seed it first.")
    if GradedScore.objects.filter(game__season_id=season).exists():
        raise ReplayError(
            f"Season {season} already has graded games (an earlier replay was kept). "
            "Reseed the database and run again."
        )


def run_replay(season: int) -> ReplayReport:
    """Replay ``season`` and audit it; the caller owns the transaction.

    Game rows are rewritten and put back as the walk goes, so call this inside
    ``transaction.atomic()`` and roll back to leave the database as it was. The
    clock is faked only inside the call.

    Raises:
        ReplayError: If the season cannot be replayed.
        ReplayIntegrityError: If an audit rule was broken.
    """
    _check_start(season)
    # Cached as-of rankings from an earlier run must not stand in for this one.
    cache.clear()
    _backdate_inputs(season)
    hidden = _hide_results(season)
    events = _events(season, hidden)
    if not events:
        raise ReplayError(f"Season {season} has no games to walk.")
    first_kickoff = (
        Game.objects.filter(season_id=season, start_date__isnull=False)
        .order_by("start_date")
        .values_list("start_date", flat=True)
        .first()
    )
    if first_kickoff is None:  # pragma: no cover - _check_start saw a dated game
        raise ReplayError(f"No dated games for season {season}")
    owner = _replay_user()
    sweeps = picks = no_picks = missed = graded = 0
    pick_prints: dict[int, str] = {}
    model_print = ""
    violations: list[str] = []
    with time_machine.travel(first_kickoff - MODEL_LEAD, tick=False) as clock:
        model = _make_model(season, owner)
        for event in events:
            clock.move_to(event.at)
            if event.kind == _SWEEP:
                summary = run_lock_sweep()
                sweeps += 1
                picks += summary.picks
                no_picks += summary.no_picks
                missed += summary.missed
                if summary.failed_models:
                    violations.append(f"sweep at {event.at.isoformat()} failed")
                current, frozen = _fingerprint(model)
                # A pick, once seen, must read the same forever.
                for pick_id, print_ in current.items():
                    if pick_prints.setdefault(pick_id, print_) != print_:
                        violations.append(f"pick {pick_id} changed after locking")
                model_print = model_print or frozen
                if frozen and frozen != model_print:
                    violations.append("the model's frozen fields changed")
            else:
                _restore(hidden, event.game_ids)
                weeks = {hidden[game_id].week for game_id in event.game_ids}
                graded += grade_games(games_needing_grading(season, weeks))
        last_event = events[-1].at
        violations += _final_checks(model, season, pick_prints, model_print)
    if violations:
        raise ReplayIntegrityError(violations)
    result_count = GradeResult.objects.filter(model=model).count()
    logger.info(
        "Replayed season %d: %d sweeps, %d picks, %d graded games",
        season,
        sweeps,
        picks,
        graded,
    )
    return ReplayReport(
        season=season,
        games=len(hidden),
        weeks=len({h.week for h in hidden.values()}),
        sweeps=sweeps,
        picks=picks,
        no_picks=no_picks,
        missed_locks=missed,
        graded_games=graded,
        grade_results=result_count,
        first_event=events[0].at,
        last_event=last_event,
        digest=_compute_digest(model),
    )


def _final_checks(
    model: PredictiveModel,
    season: int,
    pick_prints: dict[int, str],
    model_print: str,
) -> list[str]:
    """Audit the finished walk and grade a second time to prove it changes nothing."""
    violations = audit(model)
    before = _compute_digest(model)
    every_week = set(
        Game.objects.filter(season_id=season).values_list("week", flat=True)
    )
    leftover = games_needing_grading(season, every_week)
    if leftover:
        violations.append(f"{len(leftover)} final games were never graded")
    final_ids = list(
        Game.objects.filter(season_id=season, completed=True).values_list(
            "pk", flat=True
        )
    )
    if grade_games(final_ids):
        violations.append("grading a second time graded games again")
    if _compute_digest(model) != before:
        violations.append("grading again changed the grades")
    current, frozen = _fingerprint(model)
    for pick_id, print_ in current.items():
        if pick_prints.get(pick_id, print_) != print_:
            violations.append(f"pick {pick_id} changed after locking")
    if model_print and frozen != model_print:
        violations.append("the model's frozen fields changed")
    return violations
