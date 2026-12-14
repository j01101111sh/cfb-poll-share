"""Enter a 12-team 2025 playoff field that stays open, for ``manage.py shell -c``.

The staff form in ``test_06`` seeds the first twelve teams by name. This seeds
twelve teams that never met in a postseason game, because the bracket pages close
once a real postseason game between two field teams has kicked off, and the
sample has one. It replaces any field already entered for the season (the first
kickoff is far in the future, so the field is never frozen). Safe to run twice.
Prints ``seeded <n>``. Settings: the development ones.
"""

from datetime import UTC, datetime

from accounts.models import User
from predictions.services.playoff_field import save_field
from stats.models import Game, SeasonType, TeamSeason

SEASON = 2025
FORMAT = "cfp-12"
FIRST_KICKOFF = datetime(2099, 12, 20, 20, 0, tzinfo=UTC)

# Seed the teams that scored the most first, then any other team of the season.
points: dict[int, list[int]] = {}
for game in Game.objects.filter(season_id=SEASON, completed=True):
    if game.home_points is None or game.away_points is None:
        continue
    points.setdefault(game.home_team_season_id, []).append(game.home_points)
    points.setdefault(game.away_team_season_id, []).append(game.away_points)
everyone = list(
    TeamSeason.objects.filter(season_id=SEASON).values_list("pk", flat=True)
)
ranked = sorted(
    everyone,
    key=lambda team: -sum(points[team]) / len(points[team]) if team in points else 1,
)
# Brackets close once a real postseason game between two field teams has kicked
# off, and the sample has such games. Skip any team that already met a chosen
# team in the postseason, so the field stays open.
met: set[frozenset[int]] = {
    frozenset((game.home_team_season_id, game.away_team_season_id))
    for game in Game.objects.filter(
        season_id=SEASON,
        season_type=SeasonType.POSTSEASON,
        cancelled=False,
        missing_from_feed=False,
    )
}
chosen: list[int] = []
for team in ranked:
    if len(chosen) < 12 and all(
        frozenset((team, other)) not in met for other in chosen
    ):
        chosen.append(team)
assert len(chosen) == 12, (
    "the sample needs twelve teams that never met in the postseason"
)
seeds = dict(enumerate(chosen, start=1))
admin = User.objects.filter(is_staff=True).first()
assert admin is not None
save_field(admin, SEASON, FORMAT, seeds, FIRST_KICKOFF)
print(f"seeded {len(seeds)}")  # noqa: T201  # the caller reads this line
