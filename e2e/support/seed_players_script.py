"""Add a few synthetic players to the sample season, for ``manage.py shell -c``.

The recorded sample has no players, so the player leaderboard is empty and no
test can open a profile (see docs/e2e.md). This gives four players on the
sample's teams (two quarterbacks, two running backs) with passing or rushing
season totals, the way the player-season sync would have stored them. Safe to
run twice: players, seasons and stats are matched on their natural keys. Prints
``seeded <n>``. It also switches the player stats feature on. Settings: the development ones (the same as the seed command).
"""

from core.models import SiteSetting
from stats.models import (
    Player,
    PlayerSeason,
    PlayerSeasonStat,
    StatDefinition,
    TeamSeason,
)

SEASON = 2025

# (CFBD id, name, team school, position, jersey, class year, stats by key suffix)
PLAYERS: tuple[tuple[str, str, str, str, int, int, dict[str, float]], ...] = (
    (
        "e2e-qb-1",
        "Avery Quill",
        "Birkdale College",
        "QB",
        7,
        3,
        {
            "passing_completions": 180,
            "passing_attempts": 280,
            "passing_yards": 2400,
            "passing_tds": 20,
            "passing_interceptions": 5,
        },
    ),
    (
        "e2e-qb-2",
        "Rory Bench",
        "Dremfield Christian",
        "QB",
        12,
        2,
        {
            "passing_completions": 120,
            "passing_attempts": 220,
            "passing_yards": 1500,
            "passing_tds": 9,
            "passing_interceptions": 8,
        },
    ),
    (
        "e2e-rb-1",
        "Marcus Dunmore",
        "Iverbury State",
        "RB",
        22,
        4,
        {
            "rushing_carries": 150,
            "rushing_yards": 800,
            "rushing_tds": 8,
            "rushing_long": 52,
        },
    ),
    (
        "e2e-rb-2",
        "Tobin Hale",
        "Birkdale College",
        "RB",
        28,
        1,
        {
            "rushing_carries": 120,
            "rushing_yards": 640,
            "rushing_tds": 5,
            "rushing_long": 31,
        },
    ),
)

definitions = {d.key: d for d in StatDefinition.objects.filter(entity="player")}
team_seasons = {
    ts.team.school: ts
    for ts in TeamSeason.objects.filter(season_id=SEASON).select_related("team")
}
for cfbd_id, name, school, position, jersey, class_year, stats in PLAYERS:
    player, _ = Player.objects.get_or_create(cfbd_id=cfbd_id, defaults={"name": name})
    team_season = team_seasons[school]
    player_season, _ = PlayerSeason.objects.get_or_create(
        player=player,
        season_id=SEASON,
        team_season=team_season,
        defaults={"position": position, "jersey": jersey, "class_year": class_year},
    )
    for suffix, value in stats.items():
        PlayerSeasonStat.objects.update_or_create(
            player_season=player_season,
            stat_definition=definitions[f"player.{suffix}"],
            defaults={"value": value},
        )
# Player stats are off by default (#730); the player pages need them on.
SiteSetting.objects.update_or_create(
    key="FEATURE_PLAYER_STATS", defaults={"value": "true"}
)
print(f"seeded {len(PLAYERS)}")  # noqa: T201  # the caller reads this line
