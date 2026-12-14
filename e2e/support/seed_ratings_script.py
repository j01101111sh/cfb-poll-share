"""Add computer ratings to the sample season, for ``manage.py shell -c``.

The recorded sample has no computer ratings, so rating sources, the BCS-style
comparison, and strength of record (which rates opponents by SP+) have nothing
to read. This stores a regular-season week 3 snapshot of SP+ and FPI for every
2025 team, plus each team's SP+ as the ``team.sp_rating`` season stat that
strength of record reads. Values are synthetic: teams are ordered by school
name, and FPI runs the other way so the two systems disagree. Safe to run twice
(rows are matched on their natural keys). Prints ``seeded <n>``. Settings: the
development ones.
"""

from stats.models import (
    RatingSystem,
    SeasonType,
    StatDefinition,
    TeamRating,
    TeamSeason,
    TeamSeasonStat,
)

SEASON = 2025
WEEK = 3

team_seasons = list(
    TeamSeason.objects.filter(season_id=SEASON).order_by("team__school", "pk")
)
sp_definition = StatDefinition.objects.get(key="team.sp_rating")
total = len(team_seasons)
written = 0
for index, team_season in enumerate(team_seasons):
    sp_value = 30.0 - 1.5 * index
    for system, value in (
        (RatingSystem.SP, sp_value),
        (RatingSystem.FPI, -10.0 + 1.0 * index),
    ):
        TeamRating.objects.update_or_create(
            season_id=SEASON,
            season_type=SeasonType.REGULAR,
            week=WEEK,
            system=system,
            team_season=team_season,
            defaults={"value": value},
        )
        written += 1
    TeamSeasonStat.objects.update_or_create(
        team_season=team_season,
        stat_definition=sp_definition,
        defaults={"value": sp_value},
    )
print(f"seeded {written} of {total * 2}")  # noqa: T201  # the caller reads this line
