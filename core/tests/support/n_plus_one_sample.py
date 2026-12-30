"""Stand-in application code with an N+1, for the tests of the checker."""

from stats.models import TeamSeason


def school_names() -> list[str]:
    """Return every team's school, loading each team lazily."""
    return [season.team.school for season in TeamSeason.objects.all()]
