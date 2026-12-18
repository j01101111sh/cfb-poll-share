"""More games and box scores for the recorded sample, so models have history.

The recorded sample is a trimmed slice of one season: nine games, no per-game
box scores, and almost no team plays twice. A model scores teams from games
played before a kickoff, so on the sample it could never make a pick, a bracket
could not score its field, and every scorecard would be empty.

When the season has few finished games, this adds a synthetic schedule: ten
more regular-season weeks in which every FBS and FCS team plays, with final
scores, a pregame betting line and a box score for every game (the sample's nine
included). Team strength comes from a hash of the team id, so stronger teams
win more often and a model has a real signal to find. Nothing is random: the
same database always gets the same games. Rows are found by game id, so a
rerun adds nothing. A snapshot with a full season is left alone.

The games are fake, like the sample's team names, and are dev-only data.
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction

from core.services.dev_community.demo_season import DemoSeason, played_games
from stats.models import (
    BettingLine,
    Game,
    SeasonType,
    StatDefinition,
    TeamGameStat,
    TeamSeason,
)

logger = logging.getLogger(__name__)

# A season with at least this many finished games is real data; leave it alone.
FULL_SEASON_GAMES = 40
# Needed to pair teams into a schedule.
MIN_TEAMS = 8
# Ten weeks give the models plenty of history and still end before the postseason.
EXTRA_WEEKS = 10
# Game ids of the demo schedule: far above any id CFBD hands out.
ID_BASE = 9_000_000_000
LINE_PROVIDER = "Demo Book"
# Kickoff time of the demo games.
KICKOFF = time(17, 0)

BOX_SCORE_KEYS = (
    "team.total_yards",
    "team.rushing_yards",
    "team.passing_yards",
    "team.rushing_attempts",
    "team.first_downs",
    "team.turnovers_lost",
    "team.sacks",
)


@dataclass(frozen=True, slots=True)
class ScheduleReport:
    """What the demo schedule added."""

    games: int
    box_score_rows: int


def _unit(*parts: object) -> float:
    """Return a stable number in [0, 1) from ``parts``."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return digest[0] / 256


def strength(team_id: int) -> float:
    """Return a team's fixed strength in [-1, 1]."""
    return _unit("strength", team_id) * 2 - 1


def _rounds(teams: list[TeamSeason]) -> list[list[tuple[TeamSeason, TeamSeason]]]:
    """Pair every team with another each round (round robin, circle method)."""
    items: list[TeamSeason | None] = list(teams)
    if len(items) % 2:
        items.append(None)  # a bye
    half = len(items) // 2
    rounds = []
    for _ in range(len(items) - 1):
        pairs = [
            (items[i], items[-1 - i])
            for i in range(half)
            if items[i] is not None and items[-1 - i] is not None
        ]
        rounds.append([(a, b) for a, b in pairs if a is not None and b is not None])
        items = [items[0], items[-1], *items[1:-1]]
    return rounds


def _points(game_id: int, side: str, team_id: int, opponent_id: int) -> int:
    """Return the points one team scores: its strength against the other's."""
    edge = strength(team_id) - strength(opponent_id) * 0.5
    noise = _unit("points", game_id, side) - 0.5
    return max(0, round(27 + 9 * edge + 20 * noise))


def _spread(home_id: int, away_id: int) -> Decimal:
    """Return the pregame spread (home view, negative favors home), to a half point."""
    edge = (strength(home_id) - strength(away_id)) * 9 + 2.5
    return Decimal(str(round(-edge * 2) / 2))


def _first_week(season: DemoSeason) -> tuple[int, datetime]:
    """Return the week number and Saturday after the last regular-season game."""
    last = (
        Game.objects.filter(
            season_id=season.year,
            season_type=SeasonType.REGULAR,
            start_date__isnull=False,
            cfbd_id__lt=ID_BASE,
        )
        .order_by("-start_date")
        .first()
    )
    if last is None or last.start_date is None:
        return 1, datetime.combine(
            season.first_kickoff.date(), KICKOFF, season.first_kickoff.tzinfo
        )
    day = last.start_date.date() + timedelta(days=7)
    return last.week + 1, datetime.combine(day, KICKOFF, last.start_date.tzinfo)


def _add_games(season: DemoSeason) -> int:
    """Create the extra weeks of games; return how many were new."""
    teams = list(
        TeamSeason.objects.filter(
            season_id=season.year, classification__in=("fbs", "fcs")
        )
        .select_related("team")
        .order_by("team__school")
    )
    if len(teams) < MIN_TEAMS:
        return 0
    first_week, first_day = _first_week(season)
    made = 0
    for index, pairs in enumerate(_rounds(teams)[:EXTRA_WEEKS]):
        for slot, (one, two) in enumerate(pairs):
            home, away = (one, two) if index % 2 == 0 else (two, one)
            game_id = ID_BASE + index * 100 + slot
            home_points = _points(game_id, "home", home.team_id, away.team_id)
            away_points = _points(game_id, "away", away.team_id, home.team_id)
            if home_points == away_points:
                home_points += 3
            kickoff = first_day + timedelta(weeks=index, hours=slot % 3)
            game, created = Game.objects.get_or_create(
                cfbd_id=game_id,
                defaults={
                    "season_id": season.year,
                    "week": first_week + index,
                    "season_type": SeasonType.REGULAR,
                    "start_date": kickoff,
                    "conference_game": home.conference_id is not None
                    and home.conference_id == away.conference_id,
                    "home_team_season": home,
                    "away_team_season": away,
                    "home_points": home_points,
                    "away_points": away_points,
                    "completed": True,
                },
            )
            if created:
                made += 1
            BettingLine.objects.get_or_create(
                game=game,
                provider=LINE_PROVIDER,
                fetched_at=kickoff - timedelta(days=2),
                defaults={"spread": _spread(home.team_id, away.team_id)},
            )
    return made


def _box_score(
    game: Game, side: str, team_id: int, points: int, opponent_id: int
) -> dict[str, float]:
    """Return one team's synthetic box score, tied to its points and strength."""
    noise = _unit("yards", game.cfbd_id, side) - 0.5
    total = max(120, round(330 + 7 * (points - 27) + 70 * noise))
    rushing_share = 0.32 + 0.2 * _unit("share", game.cfbd_id, side)
    rushing = round(total * rushing_share)
    giveaways = max(
        0,
        round(
            1.4
            - 1.2 * (strength(team_id) - strength(opponent_id)) / 2
            + 2 * (_unit("turnovers", game.cfbd_id, side) - 0.5)
        ),
    )
    return {
        "team.total_yards": float(total),
        "team.rushing_yards": float(rushing),
        "team.passing_yards": float(total - rushing),
        "team.rushing_attempts": float(round(rushing / 4.2)),
        "team.first_downs": float(round(total / 15.5)),
        "team.turnovers_lost": float(giveaways),
        "team.sacks": float(round(2 + 3 * _unit("sacks", game.cfbd_id, side))),
    }


def _add_box_scores(season: DemoSeason) -> int:
    """Write box scores for every finished game that has none; return rows made."""
    stats = {d.key: d for d in StatDefinition.objects.filter(key__in=BOX_SCORE_KEYS)}
    have = set(
        TeamGameStat.objects.filter(game__season_id=season.year).values_list(
            "game_id", flat=True
        )
    )
    rows = []
    for game in played_games(season):
        if game.pk in have or game.home_points is None or game.away_points is None:
            continue
        sides = (
            ("home", game.home_team_season, game.home_points, game.away_team_season),
            ("away", game.away_team_season, game.away_points, game.home_team_season),
        )
        for side, team_season, points, other in sides:
            box = _box_score(game, side, team_season.team_id, points, other.team_id)
            rows.extend(
                TeamGameStat(
                    game=game,
                    team_season=team_season,
                    stat_definition=stats[key],
                    value=value,
                )
                for key, value in box.items()
                if key in stats
            )
    TeamGameStat.objects.bulk_create(rows, ignore_conflicts=True)
    return len(rows)


def seed_demo_schedule(season: DemoSeason) -> ScheduleReport:
    """Add the demo games and box scores if the season is the thin sample.

    Does nothing on a season with ``FULL_SEASON_GAMES`` or more finished games.
    """
    if (
        Game.objects.filter(season_id=season.year, completed=True).count()
        >= (FULL_SEASON_GAMES)
        and not Game.objects.filter(cfbd_id__gte=ID_BASE).exists()
    ):
        return ScheduleReport(0, 0)
    with transaction.atomic():
        games = _add_games(season)
        rows = _add_box_scores(season)
    logger.info("Demo schedule: %d games, %d box-score rows", games, rows)
    return ScheduleReport(games, rows)
