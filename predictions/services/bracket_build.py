"""Make a model's whole bracket up front, and lock it before the first kickoff.

The model scores every seeded team from games that kicked off before the
cutoff, then picks the winner of every game round by round. A later round's
matchup is made of the earlier picks, so each pick records the slots that fed
it. Every later round uses the same scores, made before the lock, so nothing
that happens in the playoff can reach a pick (``model-integrity``).

Making a bracket is what locks it: ``create_bracket`` writes the bracket and
all its picks in one transaction, only while the clock is before the field's
first kickoff, and the rows are never changed afterwards. A team the model
cannot score stops the whole bracket; a guess is never made instead.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User
from predictions.exceptions import BracketError
from predictions.models import Bracket, BracketPick, PlayoffField, PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.bracket_formats import (
    BracketFormat,
    UnknownFormatError,
    get_format,
)
from predictions.services.bracket_real import (
    field_seeds,
    order_by_seed,
    postseason_games,
)
from predictions.services.lock import lock_model
from predictions.services.margin import MarginParameters, forecast, home_advantage
from predictions.services.parameters import parameters_for
from predictions.services.preview import preview_parameters
from predictions.services.team_scores import score_teams_as_of
from rankings.models import Visibility
from stats.models import TeamSeason

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PlannedPick:
    """One pick of a bracket that has been planned but may not be stored."""

    slot: str
    round: int
    home: int
    away: int
    home_seed: int
    away_seed: int
    home_from: str
    away_from: str
    picked: int
    home_score: float
    away_score: float
    margin: float
    home_win_probability: float
    toss_up: bool
    hfa_applied: float
    points: int


@dataclass(frozen=True, slots=True)
class BracketPlan:
    """Every pick of a bracket, as the model would make them at ``cutoff``."""

    format: BracketFormat
    seeds: dict[int, int]
    picks: tuple[PlannedPick, ...]
    cutoff: datetime
    params: MarginParameters
    params_stored: bool


def field_format(field: PlayoffField) -> BracketFormat:
    """Return the field's format, or raise ``BracketError`` if it is unknown."""
    try:
        return get_format(field.format_slug)
    except UnknownFormatError:
        raise BracketError(f"Unknown bracket format {field.format_slug!r}.") from None


def check_open(field: PlayoffField, now: datetime) -> None:
    """Raise ``BracketError`` unless brackets may still be made at ``now``.

    Brackets close at the field's first kickoff. A real playoff game that has
    already kicked off also closes them, in case that time was entered late.
    """
    if now >= field.lock_at:
        raise BracketError("The playoff has started, so brackets are locked.")
    if any(
        game.start_date is not None and game.start_date <= now
        for game in postseason_games(field)
    ):
        raise BracketError("A playoff game has already kicked off.")


def plan_bracket(
    model: PredictiveModel,
    field: PlayoffField,
    params: MarginParameters,
    *,
    now: datetime,
    params_stored: bool,
) -> BracketPlan:
    """Pick every game of the field's bracket with ``model``, using only data before ``now``.

    Raises ``BracketError`` if the field is incomplete, brackets are closed or a
    team cannot be scored. Nothing is stored.
    """
    fmt = field_format(field)
    seeds = field_seeds(field)
    if set(seeds) != set(range(1, fmt.team_count + 1)):
        raise BracketError(
            f"The field needs all {fmt.team_count} seeds before brackets can be made."
        )
    check_open(field, now)
    seed_of = {team: seed for seed, team in seeds.items()}
    team_ids = dict(
        TeamSeason.objects.filter(pk__in=seeds.values()).values_list("pk", "team_id")
    )
    schools = dict(
        TeamSeason.objects.filter(pk__in=seeds.values()).values_list(
            "pk", "team__school"
        )
    )
    scores = score_teams_as_of(model, field.season_id, now).scores
    missing = sorted(
        schools[team] for team in seeds.values() if team_ids[team] not in scores
    )
    if missing:
        raise BracketError(
            f"No score for {', '.join(missing)}: the model cannot pick a game "
            "it cannot score, and a guess is never made."
        )
    picked: dict[str, PlannedPick] = {}
    for slot in fmt.ordered_slots():
        entrants: list[tuple[int, str]] = []
        for side in slot.sides:
            if side.seed is not None:
                entrants.append((seeds[side.seed], ""))
            else:
                assert side.winner_of is not None  # a validated side
                entrants.append((picked[side.winner_of].picked, side.winner_of))
        home, away = order_by_seed(entrants[0][0], entrants[1][0], seed_of)
        sources = dict(entrants)
        rnd = fmt.round(slot.round)
        home_score = scores[team_ids[home]].composite
        away_score = scores[team_ids[away]].composite
        result = forecast(params, home_score, away_score, neutral_site=rnd.neutral_site)
        picked[slot.id] = PlannedPick(
            slot=slot.id,
            round=slot.round,
            home=home,
            away=away,
            home_seed=seed_of[home],
            away_seed=seed_of[away],
            home_from=sources[home],
            away_from=sources[away],
            picked=home if result.pick_home else away,
            home_score=home_score,
            away_score=away_score,
            margin=result.margin,
            home_win_probability=result.home_win_probability,
            toss_up=result.toss_up,
            hfa_applied=home_advantage(params, neutral_site=rnd.neutral_site),
            points=rnd.points,
        )
    return BracketPlan(
        format=fmt,
        seeds=seeds,
        picks=tuple(picked[slot.id] for slot in fmt.ordered_slots()),
        cutoff=now,
        params=params,
        params_stored=params_stored,
    )


def preview_bracket(
    model: PredictiveModel, field: PlayoffField, *, now: datetime | None = None
) -> BracketPlan:
    """Return the bracket ``model`` would make now. Nothing is stored or locked."""
    params, stored = preview_parameters(model)
    return plan_bracket(
        model, field, params, now=now or timezone.now(), params_stored=stored
    )


def default_name(model: PredictiveModel, field: PlayoffField) -> str:
    """Return the name a new bracket gets."""
    return f"{model.name} {field.season_id} bracket"


def create_bracket(
    user: User,
    model: PredictiveModel,
    field: PlayoffField,
    *,
    now: datetime | None = None,
    clock: Callable[[], datetime] | None = None,
    name: str = "",
    visibility: str = Visibility.LINK_ONLY,
) -> Bracket:
    """Make and lock a bracket for ``model``'s owner.

    Only the model's owner may. ``now`` is the moment whose data the picks
    use; ``clock`` (default ``now``) is read again inside the transaction, so a
    slow run cannot lock a bracket after the first kickoff. A second bracket
    for the same model and field is the next version, with the first as its
    parent. Raises ``PermissionDenied`` or ``BracketError``.
    """
    require_model_edit(user, model)
    if model.retired_at is not None:
        raise BracketError("A retired model cannot make a bracket.")
    moment = now or timezone.now()
    recheck = clock if clock is not None else (lambda: moment)
    margin_params = parameters_for(model, field.season_id)
    plan = plan_bracket(model, field, margin_params, now=moment, params_stored=True)
    try:
        with transaction.atomic():
            fresh = PlayoffField.objects.select_for_update().get(pk=field.pk)
            if fresh.lock_at != field.lock_at or field_seeds(fresh) != plan.seeds:
                raise BracketError("The field changed while the bracket was made.")
            check_open(fresh, recheck())
            lock_model(model)
            latest = (
                Bracket.objects.filter(model=model, field=field)
                .order_by("-version")
                .first()
            )
            version = latest.version + 1 if latest is not None else 1
            bracket = Bracket.objects.create(
                owner=user,
                model=model,
                field=field,
                version=version,
                slug=f"{model.slug}-{field.season_id}-{field.format_slug}-b{version}",
                name=name.strip() or default_name(model, field),
                visibility=visibility,
                parent=latest,
                format_snapshot=plan.format.to_dict(),
                seeds={str(seed): team for seed, team in plan.seeds.items()},
                cutoff=plan.cutoff,
                k=margin_params.k,
                sigma=margin_params.sigma,
                hfa_points=margin_params.hfa,
                locked_at=timezone.now(),
            )
            BracketPick.objects.bulk_create(
                BracketPick(
                    bracket=bracket,
                    slot=item.slot,
                    round=item.round,
                    home_team_season_id=item.home,
                    away_team_season_id=item.away,
                    home_seed=item.home_seed,
                    away_seed=item.away_seed,
                    home_from=item.home_from,
                    away_from=item.away_from,
                    picked_team_season_id=item.picked,
                    home_score=item.home_score,
                    away_score=item.away_score,
                    margin=item.margin,
                    home_win_probability=item.home_win_probability,
                    toss_up=item.toss_up,
                    hfa_applied=item.hfa_applied,
                    points=item.points,
                )
                for item in plan.picks
            )
    except IntegrityError:
        raise BracketError(
            "This bracket was just made; reload and try again."
        ) from None
    logger.info("Bracket %s locked for model %s", bracket.pk, model.pk)
    return bracket
