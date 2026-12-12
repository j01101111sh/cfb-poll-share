"""The weekly slate: every game of a week with all visible models' locked picks.

Only locked ``Pick`` rows are read, never a provisional preview, and only from
models the viewer may see: public (``instance_public``) models plus the
viewer's own. Nothing here is stored and CFBD is never called. Once a game is
final the same row doubles as a recap, so a week's slate can be reopened to see
which results swung the standings.

A game is a *disagreement* when the models split, or when at least half of them
pick against the Vegas favorite (``MIN_SPLIT_SHARE`` and ``VEGAS_DISSENT_SHARE``).
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from django.db.models import Q

from predictions.models import Pick, PickStatus, PredictiveModel
from rankings.models import Visibility
from rankings.services.access import Actor
from stats.models import Game, SeasonType
from stats.services.betting_lines import Favorite, consensus_line
from stats.services.season import current_season

logger = logging.getLogger(__name__)

# The smaller side of a split must hold at least this share of the picks.
MIN_SPLIT_SHARE = 1 / 3
# This share of picks (or more) against the Vegas favorite flags a game.
VEGAS_DISSENT_SHARE = 0.5

VIEW_ALL = "all"
VIEW_DISAGREEMENTS = "disagreements"


@dataclass(frozen=True, slots=True)
class SlatePick:
    """One visible model's locked pick on one game.

    ``correct`` is None until the game is final (and for a tie).
    """

    model: PredictiveModel
    pick_home: bool
    margin: float | None
    home_win_probability: float | None
    correct: bool | None


@dataclass(frozen=True, slots=True)
class SlateGame:
    """One game with its picks, the model consensus and the Vegas line."""

    game: Game
    picks: tuple[SlatePick, ...]
    home_votes: int
    away_votes: int
    spread: Decimal | None
    vegas_favorite: Favorite | None
    split: bool
    against_vegas: bool

    @property
    def disagreement(self) -> bool:
        """Return whether the models split or break from Vegas."""
        return self.split or self.against_vegas

    @property
    def consensus_home(self) -> bool | None:
        """Return True/False for a strict majority for home/away, None on a tie."""
        if self.home_votes == self.away_votes:
            return None
        return self.home_votes > self.away_votes

    @property
    def winner_home(self) -> bool | None:
        """Return True if home won, False if away won, None if not final or tied."""
        game = self.game
        if not game.completed or game.home_points is None or game.away_points is None:
            return None
        if game.home_points == game.away_points:
            return None
        return game.home_points > game.away_points

    @property
    def swung(self) -> bool:
        """Return whether this final result split the models into right and wrong."""
        graded = [p.correct for p in self.picks if p.correct is not None]
        return len(set(graded)) == 2


@dataclass(frozen=True, slots=True)
class WeekRecord:
    """One model's results across the week's final games."""

    model: PredictiveModel
    correct: int
    graded: int

    @property
    def wrong(self) -> int:
        """Return how many graded picks were wrong."""
        return self.graded - self.correct


@dataclass(frozen=True, slots=True)
class WeeklySlate:
    """The slate for one week, ready to render."""

    season: int
    week: int
    season_type: str
    view: str
    games: tuple[SlateGame, ...]
    records: tuple[WeekRecord, ...]
    total_games: int
    final_games: int
    swing_games: tuple[SlateGame, ...]


def visible_models(user: Actor) -> list[PredictiveModel]:
    """Return the models ``user`` may see on the slate: public ones and their own."""
    query = Q(visibility=Visibility.INSTANCE_PUBLIC)
    if user is not None and user.is_authenticated:
        query |= Q(owner_id=user.pk)
    return list(PredictiveModel.objects.filter(query).select_related("owner"))


def _correct(game: Game, pick_home: bool) -> bool | None:
    """Return whether the pick was right, None if the game is not final or tied."""
    if not game.completed or game.home_points is None or game.away_points is None:
        return None
    if game.home_points == game.away_points:
        return None
    return pick_home == (game.home_points > game.away_points)


def _vegas(game: Game, now: datetime) -> tuple[Decimal | None, Favorite | None]:
    """Return the consensus spread and favorite, as of now or kickoff if earlier."""
    as_of = min(now, game.start_date) if game.start_date else now
    line = consensus_line(game, as_of)
    if line is None:
        return None, None
    return line.spread, line.favorite


def _slate_game(game: Game, picks: Sequence[SlatePick], now: datetime) -> SlateGame:
    """Build one game row, flagging splits and dissent from the Vegas favorite."""
    home = sum(1 for p in picks if p.pick_home)
    away = len(picks) - home
    spread, favorite = _vegas(game, now)
    split = len(picks) >= 2 and min(home, away) / len(picks) >= MIN_SPLIT_SHARE
    against = False
    if favorite is not None and picks:
        dissent = away if favorite is Favorite.HOME else home
        against = dissent / len(picks) >= VEGAS_DISSENT_SHARE
    return SlateGame(
        game=game,
        picks=tuple(picks),
        home_votes=home,
        away_votes=away,
        spread=spread,
        vegas_favorite=favorite,
        split=split,
        against_vegas=against,
    )


def _records(games: Sequence[SlateGame]) -> tuple[WeekRecord, ...]:
    """Return each model's right/graded count for the week, best first."""
    tally: dict[int, list[int]] = {}
    models: dict[int, PredictiveModel] = {}
    for slate_game in games:
        for pick in slate_game.picks:
            if pick.correct is None:
                continue
            models[pick.model.pk] = pick.model
            row = tally.setdefault(pick.model.pk, [0, 0])
            row[0] += int(pick.correct)
            row[1] += 1
    records = [WeekRecord(models[pk], c, n) for pk, (c, n) in tally.items()]
    records.sort(key=lambda r: (-r.correct, r.graded, r.model.name, r.model.pk))
    return tuple(records)


def default_week(season: int, season_type: str, *, now: datetime | None = None) -> int:
    """Return the week to open: the next one with an unfinished game, else the last.

    Returns 1 when the season has no games of that part yet.
    """
    moment = now or datetime.now(UTC)
    games = Game.objects.filter(
        season_id=season, season_type=season_type, cancelled=False
    )
    upcoming = games.filter(completed=False, start_date__gte=moment).order_by(
        "start_date"
    )
    first = upcoming.first()
    if first is not None:
        return int(first.week)
    last = games.order_by("-week").first()
    return int(last.week) if last is not None else 1


def default_season_for_slate() -> int:
    """Return the season the slate opens on: the newest with games, else current."""
    current = current_season()
    if Game.objects.filter(season_id=current).exists():
        return current
    newest = Game.objects.order_by("-season_id").first()
    return int(newest.season_id) if newest is not None else current


def season_years() -> list[int]:
    """Return the seasons that have games, newest first."""
    return list(
        Game.objects.order_by("-season_id")
        .values_list("season_id", flat=True)
        .distinct()
    )


def weeks_available(season: int, season_type: str) -> list[int]:
    """Return the weeks with games for a season part, in order."""
    return list(
        Game.objects.filter(season_id=season, season_type=season_type)
        .order_by("week")
        .values_list("week", flat=True)
        .distinct()
    )


def build_slate(
    user: Actor,
    season: int,
    week: int,
    *,
    season_type: str = SeasonType.REGULAR.value,
    view: str = VIEW_ALL,
    now: datetime | None = None,
) -> WeeklySlate:
    """Return the slate for ``season`` week ``week`` as ``user`` may see it.

    Cancelled games are left out. Voided picks and ``no_pick`` rows are never
    shown. With ``view=disagreements`` only games where the models split or
    break from Vegas are listed; the totals still describe the whole week.
    """
    moment = now or datetime.now(UTC)
    games = list(
        Game.objects.filter(
            season_id=season, week=week, season_type=season_type, cancelled=False
        )
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "pk")
    )
    models = {m.pk: m for m in visible_models(user)}
    by_game: dict[int, list[SlatePick]] = {g.pk: [] for g in games}
    games_by_pk = {g.pk: g for g in games}
    picks = (
        Pick.objects.filter(
            game_id__in=by_game,
            model_id__in=models,
            status=PickStatus.PICK,
            voided_at__isnull=True,
        )
        .select_related("model")
        .order_by("model__name", "model_id")
    )
    for pick in picks:
        if pick.pick_home is None:
            continue
        by_game[pick.game_id].append(
            SlatePick(
                model=models[pick.model_id],
                pick_home=pick.pick_home,
                margin=pick.margin,
                home_win_probability=pick.home_win_probability,
                correct=_correct(games_by_pk[pick.game_id], pick.pick_home),
            )
        )
    rows = [_slate_game(g, by_game[g.pk], moment) for g in games]
    shown = [r for r in rows if r.disagreement] if view == VIEW_DISAGREEMENTS else rows
    logger.debug(
        "Slate %s week %s: %d games, %d shown", season, week, len(rows), len(shown)
    )
    return WeeklySlate(
        season=season,
        week=week,
        season_type=season_type,
        view=view,
        games=tuple(shown),
        records=_records(rows),
        total_games=len(rows),
        final_games=sum(1 for r in rows if r.game.completed),
        swing_games=tuple(r for r in rows if r.swung),
    )
