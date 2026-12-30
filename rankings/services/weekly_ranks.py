"""One team's place in a ranking at every poll week, for a trajectory chart.

``ranking_results.build_results`` also reads the polls, ratings and team names
it shows beside a ranking, so calling it once per week makes a page's queries
grow with the season. This reads the recipe, the week cutoffs and the data
version once, then scores each week the way ``build_results`` does: the latest
week on season-to-date stats, earlier weeks as of their first kickoff.

With the scores cached, the number of queries does not depend on the number of
weeks. A week not yet cached still reads the box scores before its own cutoff.
"""

import logging

from rankings.models import RankingConfig
from rankings.services.as_of import compute_ranking_as_of, cutoffs_by_week
from rankings.services.compute import (
    compute_ranking,
    config_components,
    data_versions,
    resolve_season,
)
from rankings.services.game_points import compute_points_ranking, config_rules
from rankings.services.ranking_results import PollWeek
from rankings.services.scoring import ScoringResult
from rankings.services.stage_config import config_specs
from stats.models import TeamSeason

logger = logging.getLogger(__name__)


def team_ranks_by_week(
    config: RankingConfig, weeks: tuple[PollWeek, ...], team_season_id: int
) -> list[int | None]:
    """Return the team's rank in ``config`` at each of ``weeks``.

    ``weeks`` must be all of the season's poll weeks, earliest first, so that
    the last one is the latest. A week that ranks nothing, or not this team,
    gives None. ``config`` is a saved ranking that is not hand-ordered; the
    caller has checked that the viewer may open it.
    """
    season = resolve_season(config)
    team_id = (
        TeamSeason.objects.filter(pk=team_season_id, season_id=season)
        .values_list("team_id", flat=True)
        .first()
    )
    components = [] if config.is_algebraic else config_components(config)
    rules = tuple(config_rules(config)) if config.is_points else ()
    specs = config_specs(config) if config.is_staged else []
    empty = not (config.is_algebraic or components or rules or specs)
    if team_id is None or empty or not weeks:
        return [None] * len(weeks)

    cutoffs = cutoffs_by_week(season)
    versions = data_versions(config, season)
    ranks: list[int | None] = []
    for week in weeks:
        past = week.key != weeks[-1].key
        cutoff = cutoffs.get((week.season_type, week.week)) if past else None
        result: ScoringResult | None
        if past and cutoff is None:
            result = None  # no dated game, so nothing to cut at
        elif config.is_points:
            result = compute_points_ranking(
                config, cutoff, rules=rules, versions=versions
            ).result
        elif past or config.needs_game_level:
            result = compute_ranking_as_of(
                config,
                cutoff,
                versions=versions,
                components=components,
                specs=specs or None,
            ).result
        else:
            result = compute_ranking(config).result
        scores = result.scores if result is not None else ()
        ranks.append(next((s.rank for s in scores if s.team_id == team_id), None))
    return ranks
