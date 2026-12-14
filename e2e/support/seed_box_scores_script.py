"""Add a box-score stat to every played game of the sample, for ``manage.py shell -c``.

The recorded sample season has team season totals and final scores but no
per-game box scores, and every option that works from games (an as-of week, a
last-N window, recency weighting, a simulation) reads ``TeamGameStat`` rows. So
those options have nothing to rank in the sample. This writes one stat,
``team.rushing_yards``, for both teams of every completed game of 2025: 100 yards
plus 7 for each point the team scored, so a team that scored more rushed more.
The numbers are synthetic. Safe to run twice (rows are matched on their natural
key). Prints ``seeded <n>``. Settings: the development ones.
"""

from stats.models import Game, StatDefinition, TeamGameStat

SEASON = 2025
STAT_KEY = "team.rushing_yards"

stat = StatDefinition.objects.get(key=STAT_KEY)
written = 0
for game in Game.objects.filter(season_id=SEASON, completed=True):
    if game.home_points is None or game.away_points is None:
        continue
    for team_season_id, points in (
        (game.home_team_season_id, game.home_points),
        (game.away_team_season_id, game.away_points),
    ):
        TeamGameStat.objects.update_or_create(
            game=game,
            team_season_id=team_season_id,
            stat_definition=stat,
            defaults={"value": 100 + 7 * points},
        )
        written += 1
print(f"seeded {written}")  # noqa: T201  # the caller reads this line
