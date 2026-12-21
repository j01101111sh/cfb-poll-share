"""Whether more than one season of data is loaded, for season filters."""

from stats.models import TeamSeason


def has_multiple_seasons() -> bool:
    """Return whether team data for two or more seasons is stored.

    A season filter with a single option does nothing, so pages hide their
    season controls when this is false. The query stops after the second
    distinct season and never calls CFBD.
    """
    years = (
        TeamSeason.objects.order_by().values_list("season_id", flat=True).distinct()[:2]
    )
    return len(years) > 1
