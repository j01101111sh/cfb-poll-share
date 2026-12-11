"""Build, store and read a model's rest-of-season projection (ADR 0012).

Standings come from completed regular-season games. Every other non-cancelled
regular-season game is simulated with probabilities from one frozen set of
ratings (``game_estimates``). Nothing here makes a pick, a grade or a CFBD call.
"""

import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from django.db import transaction
from django.utils import timezone

from predictions.models import PredictiveModel, SeasonProjection
from predictions.services.game_estimates import estimate_games
from predictions.services.season_simulation import (
    DEFAULT_RUNS,
    DEFAULT_SEED,
    SimGame,
    SimTeam,
    simulate,
)
from stats.models import Classification, Game, Season, TeamSeason
from stats.models.game import SeasonType

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProjectionRow:
    """One team's projected season, ready for a template."""

    team_id: int
    school: str
    conference: str
    wins: int
    losses: int
    expected_wins: float
    bowl_probability: float
    undefeated_probability: float | None
    conference_title_probability: float | None
    games_remaining: int
    games_unmodeled: int


@dataclass(frozen=True, slots=True)
class ProjectionView:
    """A stored projection with its rows, or no rows if none was computed."""

    projection: SeasonProjection
    rows: tuple[ProjectionRow, ...]


def _teams_and_games(
    season: int,
) -> tuple[dict[int, TeamSeason], list[Game], list[Game]]:
    """Return FBS team seasons by team id, completed games and remaining games."""
    team_seasons = {
        ts.team_id: ts
        for ts in TeamSeason.objects.filter(
            season_id=season, classification=Classification.FBS
        ).select_related("team", "conference")
    }
    games = list(
        Game.objects.filter(season_id=season, season_type=SeasonType.REGULAR)
        .exclude(cancelled=True)
        .select_related(
            "home_team_season__team",
            "home_team_season__conference",
            "away_team_season__team",
            "away_team_season__conference",
        )
    )
    done = [g for g in games if g.completed and g.home_points is not None]
    left = [g for g in games if not g.completed]
    return team_seasons, done, left


def _records(team_seasons: dict[int, TeamSeason], done: list[Game]) -> list[SimTeam]:
    """Count wins and losses so far for every FBS team."""
    tally: dict[int, list[int]] = {t: [0, 0, 0, 0] for t in team_seasons}
    for game in done:
        home = game.home_team_season
        away = game.away_team_season
        if game.home_points == game.away_points:
            continue  # a tie counts for neither side
        home_won = (game.home_points or 0) > (game.away_points or 0)
        same_conf = (
            game.conference_game
            and home.conference_id is not None
            and home.conference_id == away.conference_id
        )
        for side, won in ((home, home_won), (away, not home_won)):
            row = tally.get(side.team_id)
            if row is None:
                continue
            row[0 if won else 1] += 1
            if same_conf:
                row[2 if won else 3] += 1
    return [
        SimTeam(
            team_id=t,
            conference_id=team_seasons[t].conference_id,
            wins=w,
            losses=lo,
            conference_wins=cw,
            conference_losses=cl,
        )
        for t, (w, lo, cw, cl) in tally.items()
    ]


def compute_projection(
    model: PredictiveModel,
    season: int,
    *,
    as_of: datetime | None = None,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
) -> SeasonProjection:
    """Simulate the rest of ``season`` for ``model`` and store the result.

    Replaces any earlier projection for the pair. Ratings use only games that
    kicked off before ``as_of`` (now by default), so the result cannot see the
    future.
    """
    moment = as_of or timezone.now()
    Season.objects.get(pk=season)
    team_seasons, done, left = _teams_and_games(season)
    estimates = estimate_games(model, season, left, moment)
    sim_games = [
        SimGame(
            home_id=g.home_team_season.team_id,
            away_id=g.away_team_season.team_id,
            home_win_probability=(
                est.home_win_probability if (est := estimates.get(g.pk)) else None
            ),
            conference_game=g.conference_game,
        )
        for g in left
        if g.home_team_season.team_id in team_seasons
        or g.away_team_season.team_id in team_seasons
    ]
    teams = _records(team_seasons, done)
    result = simulate(teams, sim_games, runs=runs, seed=seed)
    payload: dict[str, Any] = {"teams": [asdict(t) for t in result.teams]}
    with transaction.atomic():
        projection, _ = SeasonProjection.objects.update_or_create(
            model=model,
            season_id=season,
            defaults={
                "as_of": moment,
                "runs": result.runs,
                "seed": result.seed,
                "games_simulated": result.games_simulated,
                "games_unmodeled": result.games_unmodeled,
                "result": payload,
            },
        )
    logger.info("Stored projection for %s, season %d", model.slug, season)
    return projection


def read_projection(model: PredictiveModel, season: int) -> ProjectionView | None:
    """Return the stored projection with named rows, or None if there is none."""
    projection = SeasonProjection.objects.filter(model=model, season_id=season).first()
    if projection is None:
        return None
    seasons = {
        ts.team_id: ts
        for ts in TeamSeason.objects.filter(season_id=season).select_related(
            "team", "conference"
        )
    }
    done = _records(
        {t: ts for t, ts in seasons.items() if ts.classification == Classification.FBS},
        _teams_and_games(season)[1],
    )
    record = {r.team_id: r for r in done}
    rows: list[ProjectionRow] = []
    for item in projection.result.get("teams", []):
        ts = seasons.get(item["team_id"])
        sim = record.get(item["team_id"])
        if ts is None or sim is None:
            continue
        rows.append(
            ProjectionRow(
                team_id=item["team_id"],
                school=ts.team.school,
                conference=ts.conference.name if ts.conference else "",
                wins=sim.wins,
                losses=sim.losses,
                expected_wins=item["expected_wins"],
                bowl_probability=item["bowl_probability"],
                undefeated_probability=item["undefeated_probability"],
                conference_title_probability=item["conference_title_probability"],
                games_remaining=item["games_remaining"],
                games_unmodeled=item["games_unmodeled"],
            )
        )
    rows.sort(key=lambda r: (-r.expected_wins, r.school))
    return ProjectionView(projection, tuple(rows))
