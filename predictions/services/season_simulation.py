"""Monte Carlo simulation of the rest of a season, on plain numbers.

This module is pure (no ORM, no settings), so it is tested on hand-made
schedules. The decision behind it is ADR 0012. Win probabilities are held
fixed for the whole run (frozen ratings); only game outcomes are drawn.

Conference race odds are the chance of finishing with the best conference win
percentage. Divisions and title games are ignored, and co-leaders share the
odds equally (a three-way tie is one third each).
"""

import logging
import random  # noqa: TID251  # a seeded, reproducible generator; nothing here is a secret (ADR 0012)
from collections import defaultdict
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Runs per simulation, and the seed used unless the caller picks another.
DEFAULT_RUNS = 5000
DEFAULT_SEED = 502

# Wins that make an FBS team bowl eligible.
BOWL_WINS = 6


@dataclass(frozen=True, slots=True)
class SimTeam:
    """A team's record so far, from completed games only."""

    team_id: int
    conference_id: int | None
    wins: int
    losses: int
    conference_wins: int
    conference_losses: int


@dataclass(frozen=True, slots=True)
class SimGame:
    """One unplayed game. ``home_win_probability`` None means not modeled."""

    home_id: int
    away_id: int
    home_win_probability: float | None
    conference_game: bool


@dataclass(frozen=True, slots=True)
class TeamOdds:
    """Simulated results for one team."""

    team_id: int
    expected_wins: float
    bowl_probability: float
    undefeated_probability: float | None
    conference_title_probability: float | None
    games_remaining: int
    games_unmodeled: int


@dataclass(frozen=True, slots=True)
class SimulationResult:
    """Odds for every team, plus how the run was made."""

    teams: tuple[TeamOdds, ...]
    runs: int
    seed: int
    games_simulated: int
    games_unmodeled: int


def simulate(
    teams: list[SimTeam],
    games: list[SimGame],
    *,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
) -> SimulationResult:
    """Play ``games`` ``runs`` times and summarize each team's season.

    The same inputs and seed always give the same result. A game with no
    probability is skipped and counted: it adds nothing to a team's wins, so
    that team has no undefeated odds and its bowl odds are a lower bound.
    """
    if runs < 1:
        raise ValueError("runs must be at least 1")
    rng = random.Random(seed)  # nosec B311  # reproducible simulation, not security
    by_id = {team.team_id: team for team in teams}
    modeled: list[SimGame] = []
    remaining: dict[int, int] = defaultdict(int)
    unmodeled: dict[int, int] = defaultdict(int)
    for game in games:
        usable = game.home_win_probability is not None
        if usable:
            modeled.append(game)
        for team_id in (game.home_id, game.away_id):
            if team_id not in by_id:
                continue  # an outside team (say an FCS opponent) has no record here
            remaining[team_id] += 1
            if not usable:
                unmodeled[team_id] += 1

    conferences: dict[int, list[int]] = defaultdict(list)
    for team in teams:
        if team.conference_id is not None:
            conferences[team.conference_id].append(team.team_id)

    win_total = dict.fromkeys(by_id, 0)
    bowl = dict.fromkeys(by_id, 0)
    perfect = dict.fromkeys(by_id, 0)
    title = dict.fromkeys(by_id, 0.0)

    for _ in range(runs):
        wins = {t: by_id[t].wins for t in by_id}
        losses = {t: by_id[t].losses for t in by_id}
        c_wins = {t: by_id[t].conference_wins for t in by_id}
        c_losses = {t: by_id[t].conference_losses for t in by_id}
        for game in modeled:
            home_won = rng.random() < (game.home_win_probability or 0.0)
            winner, loser = (
                (game.home_id, game.away_id)
                if home_won
                else (game.away_id, game.home_id)
            )
            if winner in by_id:
                wins[winner] += 1
            if loser in by_id:
                losses[loser] += 1
            if game.conference_game:
                if winner in by_id:
                    c_wins[winner] += 1
                if loser in by_id:
                    c_losses[loser] += 1
        for team_id in by_id:
            win_total[team_id] += wins[team_id]
            if wins[team_id] >= BOWL_WINS:
                bowl[team_id] += 1
            if losses[team_id] == 0:
                perfect[team_id] += 1
        for members in conferences.values():
            best = max(_win_pct(c_wins[t], c_losses[t]) for t in members)
            leaders = [t for t in members if _win_pct(c_wins[t], c_losses[t]) == best]
            for team_id in leaders:
                title[team_id] += 1.0 / len(leaders)

    odds = tuple(
        TeamOdds(
            team_id=team_id,
            expected_wins=win_total[team_id] / runs,
            bowl_probability=bowl[team_id] / runs,
            undefeated_probability=(
                None if unmodeled[team_id] else perfect[team_id] / runs
            ),
            conference_title_probability=(
                title[team_id] / runs
                if by_id[team_id].conference_id is not None
                else None
            ),
            games_remaining=remaining[team_id],
            games_unmodeled=unmodeled[team_id],
        )
        for team_id in sorted(by_id)
    )
    logger.info(
        "Simulated %d games for %d teams over %d runs",
        len(modeled),
        len(by_id),
        runs,
    )
    return SimulationResult(
        teams=odds,
        runs=runs,
        seed=seed,
        games_simulated=len(modeled),
        games_unmodeled=len(games) - len(modeled),
    )


def _win_pct(wins: int, losses: int) -> float:
    """Return a win percentage, with no games counting as zero."""
    played = wins + losses
    return wins / played if played else 0.0
