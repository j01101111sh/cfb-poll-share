"""Strength of record (SOR), defined in ADR 0008.

SOR asks how hard a team's record was to earn: the probability that a
reference team, the average of the season's top 25 by SP+ rating, would win at
least as many games as the team did against the team's schedule. A *low* value
is better: it means few good teams would have matched the record.

Each game gives the reference team a win probability from the SP+ gap, a
home-field adjustment and a normal margin distribution. The wins over a whole
schedule then follow a Poisson-binomial distribution, summed here by dynamic
programming. The result is computed per season on demand (about 130 teams of
12 games), because it needs every team's rating and cannot be a per-team SQL
expression.

SP+ ratings are season-to-date snapshots (ADR 0005), so SOR is a descriptive
stat only. As-of rankings and predictive models list it as unavailable.
"""

import logging
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence

from stats.models import TeamSeasonStat
from stats.services.game_totals import counted_games

logger = logging.getLogger(__name__)

SOR_KEY = "team.strength_of_record"
RATING_KEY = "team.sp_rating"

# Standard deviation of a game's margin around its expected value, in points.
MARGIN_SIGMA = 17.0
# Points of home-field advantage the reference team gives up (or gets).
HOME_FIELD_POINTS = 2.5
# The reference team is the mean of this many top-rated teams.
REFERENCE_TEAMS = 25
# A team with no rating (a lower-division opponent) is rated this many points
# below the lowest-rated team that has one.
UNRATED_PENALTY = 7.0


def win_probability(rating_gap: float) -> float:
    """Return the chance of winning by more than zero given an expected margin."""
    return 0.5 * (1 + math.erf(rating_gap / (MARGIN_SIGMA * math.sqrt(2))))


def at_least(probabilities: Sequence[float], wins: int) -> float:
    """Return P(at least ``wins`` of the independent games are won)."""
    if wins <= 0:
        return 1.0
    # distribution[k] = P(exactly k wins so far)
    distribution = [1.0]
    for p in probabilities:
        updated = [0.0] * (len(distribution) + 1)
        for k, mass in enumerate(distribution):
            updated[k] += mass * (1 - p)
            updated[k + 1] += mass * p
        distribution = updated
    return min(1.0, sum(distribution[wins:]))


def reference_rating(ratings: Mapping[int, float]) -> float | None:
    """Return the mean of the top ratings, or None with no ratings at all."""
    if not ratings:
        return None
    top = sorted(ratings.values(), reverse=True)[:REFERENCE_TEAMS]
    return sum(top) / len(top)


def strength_of_record(season: int) -> dict[int, float]:
    """Return ``{team season id: SOR}`` for every rated team with a game in ``season``.

    Empty when the season has no ratings. Only counted games are used (see
    ``game_totals.counted_games``), so a game never counts before it kicked off.
    """
    ratings = dict(
        TeamSeasonStat.objects.filter(
            team_season__season_id=season, stat_definition__key=RATING_KEY
        ).values_list("team_season_id", "value")
    )
    reference = reference_rating(ratings)
    if reference is None:
        return {}
    unrated = min(ratings.values()) - UNRATED_PENALTY
    probabilities: defaultdict[int, list[float]] = defaultdict(list)
    wins: defaultdict[int, int] = defaultdict(int)
    games = (
        counted_games()
        .filter(season_id=season)
        .values_list(
            "home_team_season_id",
            "away_team_season_id",
            "home_points",
            "away_points",
            "neutral_site",
        )
    )
    for home, away, home_points, away_points, neutral in games:
        # The filters in counted_games guarantee both scores are present.
        margin = (home_points or 0) - (away_points or 0)
        for team, opponent, own_margin, at_home in (
            (home, away, margin, True),
            (away, home, -margin, False),
        ):
            gap = reference - ratings.get(opponent, unrated)
            if not neutral:
                # The reference team visits a home team, and hosts a visitor.
                gap += -HOME_FIELD_POINTS if at_home else HOME_FIELD_POINTS
            probabilities[team].append(win_probability(gap))
            wins[team] += own_margin > 0
    return {
        team: at_least(probabilities[team], wins[team])
        for team in probabilities
        if team in ratings
    }
