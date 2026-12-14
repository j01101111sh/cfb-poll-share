"""Add per-game efficiency counts to the sample season, for ``manage.py shell -c``.

The sample has box scores but no efficiency counts, which the optional
``game_advanced`` sync stores (docs/game-efficiency.md). This writes the rows
that sync would have written for every completed 2025 game, directly, so there
are no CFBD calls and the feature flag is not needed. A team's numbers differ by
primary key, so the teams rank in a stable, different order. Safe to run twice:
rows are matched on their natural key. Prints ``seeded <n>``. Settings: the
development ones (the same as the seed command).
"""

from stats.models import Game, StatDefinition, TeamGameStat

SEASON = 2025
KEYS = ("team.off_plays", "team.off_successful_plays", "team.off_total_ppa")

definitions = {d.key: d for d in StatDefinition.objects.filter(key__in=KEYS)}
assert set(definitions) == set(KEYS), "run the stat definition seed first"

written = 0
games = Game.objects.filter(season_id=SEASON, completed=True).select_related(
    "home_team_season", "away_team_season"
)
for game in games:
    for team_season in (game.home_team_season, game.away_team_season):
        plays = 60.0 + game.pk % 7
        successful = round(plays * (0.35 + 0.05 * (team_season.pk % 5)))
        values = {
            "team.off_plays": plays,
            "team.off_successful_plays": float(successful),
            "team.off_total_ppa": plays * (0.05 * (team_season.pk % 5)),
        }
        for key, value in values.items():
            TeamGameStat.objects.update_or_create(
                game=game,
                team_season=team_season,
                stat_definition=definitions[key],
                defaults={"value": value},
            )
            written += 1
print(f"seeded {written}")  # noqa: T201  # the caller reads this line
