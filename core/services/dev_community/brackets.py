"""A demo 12-team playoff field, a model's locked bracket and a hand-made entry.

The field, the model bracket and the entry go through ``save_field``,
``create_bracket`` and ``save_entry`` with the clock set to a moment before
the first playoff kickoff, so the real "brackets close at kickoff" rules hold.
On the recorded sample almost no team has played before that moment, so the
model cannot score a 12-team field from box scores; there (and only there) the
bracket's scores come from the field's seeds, which an admin enters before any
kickoff. A snapshot with real box scores uses the model's own scores.
"""

import logging
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from unittest.mock import patch

from django.db import transaction

from accounts.models import User
from core.services.dev_community.box_scores import SYNTHETIC_STAT
from core.services.dev_community.demo_season import (
    DemoSeason,
    has_only_synthetic_box_scores,
    played_games,
)
from core.services.dev_community.predictive_models import ModelSet, _at
from core.services.dev_community.users import AVA, BEN, DAN, STAFF
from predictions.models import Bracket, HumanBracket, PlayoffField, PredictiveModel
from predictions.services import bracket_build
from predictions.services.bracket_formats import get_format
from predictions.services.bracket_real import field_seeds
from predictions.services.human_bracket import save_entry
from predictions.services.playoff_field import save_field
from predictions.services.team_scores import TeamScores
from rankings.models import Visibility
from rankings.services.scoring import TeamScore
from stats.models import Game, PollEntry, PollType, SeasonType, TeamSeason

logger = logging.getLogger(__name__)

FORMAT_SLUG = "cfp-12"
BRACKET_NAME = "Ground Game Rater playoff bracket"
ENTRY_NAMES = {BEN: "Ben's bracket with one upset", DAN: "Dan's chalk bracket"}


@dataclass(slots=True)
class BracketSet:
    """What the bracket seed made or found."""

    field: PlayoffField | None = None
    bracket: Bracket | None = None
    entries: int = 0


def _field_teams(season: DemoSeason, count: int) -> list[TeamSeason]:
    """Return ``count`` team seasons for the field, best known teams first.

    The newest AP poll's order, then FBS teams by name, then everyone else.
    """
    chosen: list[TeamSeason] = []
    seen: set[int] = set()

    def add(items: list[TeamSeason]) -> None:
        """Append teams not chosen yet."""
        for item in items:
            if item.pk not in seen and len(chosen) < count:
                seen.add(item.pk)
                chosen.append(item)

    latest = (
        PollEntry.objects.filter(
            poll__season_id=season.year, poll__poll_type=PollType.AP
        )
        .order_by("-poll__season_type", "-poll__week", "rank")
        .select_related("team_season__team")
    )
    add([entry.team_season for entry in latest])
    everyone = TeamSeason.objects.filter(season_id=season.year).select_related("team")
    add(list(everyone.filter(classification="fbs").order_by("team__school")))
    add(list(everyone.order_by("team__school")))
    return chosen


def _moments(season: DemoSeason, games: list[Game]) -> tuple[datetime, datetime]:
    """Return ``(now, lock_at)``: the day before the playoff, and its first kickoff."""
    postseason = [
        g.start_date
        for g in games
        if g.season_type == SeasonType.POSTSEASON and g.start_date is not None
    ]
    if postseason:
        lock_at = min(postseason) - timedelta(days=1)
    else:
        last = max(g.start_date for g in games if g.start_date is not None)
        lock_at = last + timedelta(days=4)
    return lock_at - timedelta(days=1), lock_at


type Scorer = Callable[[PredictiveModel, int, datetime], TeamScores]


def _seed_scorer(seeds: dict[int, int], real: Scorer) -> Scorer:
    """Return a scorer that fills teams the model cannot score from their seed."""
    team_of = {
        ts: ts_obj.team_id
        for ts, ts_obj in TeamSeason.objects.in_bulk(list(seeds.values())).items()
    }
    seed_of = {team_of[ts]: seed for seed, ts in seeds.items()}

    def scorer(model: PredictiveModel, season: int, cutoff: datetime) -> TeamScores:
        """Score from box scores; add a seed-based score for the rest."""
        scores = real(model, season, cutoff)
        filled = dict(scores.scores)
        for team_id, seed in seed_of.items():
            if team_id not in filled:
                value = (13 - seed) / 12
                filled[team_id] = TeamScore(
                    team_id=team_id,
                    composite=value,
                    rank=seed,
                    contributions={"demo.seed": value},
                )
        return TeamScores(cutoff, filled, scores.available, scores.unavailable)

    return scorer


def _entry_picks(field: PlayoffField, upset: bool) -> dict[str, int]:
    """Return a full set of picks: the better seed everywhere, or one upset."""
    fmt = get_format(field.format_slug)
    seeds = field_seeds(field)
    seed_of = {team: seed for seed, team in seeds.items()}
    picked: dict[str, int] = {}
    for index, slot in enumerate(fmt.ordered_slots()):
        teams = [
            seeds[side.seed] if side.seed is not None else picked[str(side.winner_of)]
            for side in slot.sides
        ]
        better, worse = sorted(teams, key=lambda team: seed_of[team])
        picked[slot.id] = worse if upset and index == 0 else better
    return picked


def seed_brackets(
    users: dict[str, User], models: ModelSet, season: DemoSeason
) -> BracketSet:
    """Create the playoff field, the model's bracket and two member entries."""
    out = BracketSet()
    model = models.main
    fmt = get_format(FORMAT_SLUG)
    games = played_games(season)
    teams = _field_teams(season, fmt.team_count)
    if model is None or len(games) < 2 or len(teams) < fmt.team_count:
        logger.warning("Not enough teams or games for a playoff bracket; skipped")
        return out
    now, lock_at = _moments(season, games)
    seeds = {seed: team.pk for seed, team in enumerate(teams, start=1)}
    with _at(now), transaction.atomic():
        field = PlayoffField.objects.filter(
            season_id=season.year, format_slug=FORMAT_SLUG
        ).first()
        if field is None:
            field = save_field(
                users[STAFF], season.year, FORMAT_SLUG, seeds, lock_at, now=now
            )
        out.field = field
        if not Bracket.objects.filter(model=model, field=field).exists():
            real = bracket_build.score_teams_as_of
            fill = (
                patch.object(
                    bracket_build,
                    "score_teams_as_of",
                    _seed_scorer(field_seeds(field), real),
                )
                if has_only_synthetic_box_scores(season, SYNTHETIC_STAT)
                else nullcontext()
            )
            with fill:
                out.bracket = bracket_build.create_bracket(
                    users[AVA],
                    model,
                    field,
                    now=now,
                    name=BRACKET_NAME,
                    visibility=Visibility.INSTANCE_PUBLIC,
                )
        for username, upset in ((BEN, True), (DAN, False)):
            if not HumanBracket.objects.filter(
                owner=users[username], field=field
            ).exists():
                save_entry(
                    users[username],
                    field,
                    _entry_picks(field, upset),
                    name=ENTRY_NAMES[username],
                    visibility=Visibility.INSTANCE_PUBLIC,
                    now=now,
                )
    out.entries = HumanBracket.objects.filter(field=out.field).count()
    out.bracket = out.bracket or Bracket.objects.filter(model=model).first()
    return out
