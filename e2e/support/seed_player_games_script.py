"""Add a player game log to the sample season, for ``manage.py shell -c``.

The four sample players (see ``seed_players_script.py``) have season totals but
no per-game rows, so a profile's game log, splits and weekly trend are empty.
This gives each player a passing or rushing line in every completed 2025 game
their team played. The numbers are synthetic: the team's points scored times
ten, so the log rises and falls with the games. Safe to run twice (rows are
matched on their natural keys). Prints ``seeded <n>``. Settings: the
development ones.
"""

from django.db.models import Q

from stats.models import Game, PlayerGameStat, PlayerSeason, StatDefinition

SEASON = 2025
STAT_BY_POSITION = {"QB": "player.passing_yards", "RB": "player.rushing_yards"}

written = 0
for player_season in PlayerSeason.objects.filter(
    team_season__season_id=SEASON, player__cfbd_id__startswith="e2e-"
).select_related("team_season", "player"):
    key = STAT_BY_POSITION.get(player_season.position)
    if key is None:
        continue
    definition = StatDefinition.objects.get(key=key)
    team_id = player_season.team_season_id
    for game in Game.objects.filter(
        Q(home_team_season_id=team_id) | Q(away_team_season_id=team_id),
        season_id=SEASON,
        completed=True,
    ):
        points = (
            game.home_points
            if game.home_team_season_id == team_id
            else game.away_points
        )
        PlayerGameStat.objects.update_or_create(
            game=game,
            player_season=player_season,
            stat_definition=definition,
            defaults={"value": 10 * (points or 0)},
        )
        written += 1
print(f"seeded {written}")  # noqa: T201  # the caller reads this line
