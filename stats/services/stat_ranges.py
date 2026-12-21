"""Plausible value ranges for stored stats, by unit.

A range is deliberately wide: it catches parsing slips (a percentage stored as
a fraction times 100, a count in the millions, NaN) and not a bad season.
"""

import math

from stats.models import StatUnit

# Inclusive (low, high) bounds for one season-long value, by unit.
RANGES: dict[str, tuple[float, float]] = {
    StatUnit.COUNT: (0, 10_000),
    StatUnit.YARDS: (-1_000, 25_000),
    StatUnit.POINTS: (0, 3_000),
    StatUnit.PERCENT: (0, 100),
    StatUnit.FRACTION: (0, 1),
    StatUnit.PPA: (-5, 5),
    StatUnit.SECONDS: (0, 70_000),
}

# Season-total PPA stats share the ``ppa`` unit with per-play averages but are
# sums over roughly a thousand plays, so real totals stay within about +-1,000.
_TOTAL_PPA_RANGE = (-2_000.0, 2_000.0)
# Per-play and per-carry yardage averages sit between 0 and 100 for a team, and
# a player's average can dip below zero on a handful of plays.
_TEAM_YARDS_AVERAGE_RANGE = (0.0, 100.0)
_LINE_YARDS_RANGE = (0.0, 7.0)
_SECOND_LEVEL_YARDS_RANGE = (0.0, 6.0)
_OPEN_FIELD_YARDS_RANGE = (0.0, 15.0)
_PLAYER_YARDS_AVERAGE_RANGE = (-100.0, 100.0)
# No single play goes further than the length of the field. A player whose only
# touches lose yards has a negative longest play, so the floor is below zero.
_LONGEST_PLAY_RANGE = (-40.0, 100.0)
_LONGEST_KICK_RANGE = (0.0, 100.0)
# The longest field goal on record is 69 yards.
_LONGEST_FIELD_GOAL_RANGE = (0.0, 75.0)

# Stats whose natural range differs from their unit's, keyed by stat key. The
# ranges are generous: they catch parsing slips, not a record-setting season.
KEY_RANGES: dict[str, tuple[float, float]] = {
    "team.off_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_total_ppa": _TOTAL_PPA_RANGE,
    "team.off_successful_ppa": _TOTAL_PPA_RANGE,
    "team.def_successful_ppa": _TOTAL_PPA_RANGE,
    "team.off_passing_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_passing_total_ppa": _TOTAL_PPA_RANGE,
    "team.off_rushing_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_rushing_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_passing_downs_total_ppa": _TOTAL_PPA_RANGE,
    # SP+ is a margin against an average team, so below-average teams are
    # negative; the ``points`` unit alone would flag them all.
    "team.sp_rating": (-100, 100),
    # Points per scoring opportunity: about 3 to 6, and 7 at most in practice.
    "team.off_points_per_opportunity": (0, 8),
    "team.def_points_per_opportunity": (0, 8),
    # Kicking points are field goals (3) and extra points (1). The NCAA season
    # record for a kicker is 157; a team can combine two kickers.
    "player.kicking_points": (0, 200),
    "team.kicking_points": (0, 250),
    # Yardage rate stats, which the ``yards`` unit would otherwise allow up to
    # 25,000.
    "team.off_line_yards": _LINE_YARDS_RANGE,
    "team.def_line_yards": _LINE_YARDS_RANGE,
    "team.off_second_level_yards": _SECOND_LEVEL_YARDS_RANGE,
    "team.def_second_level_yards": _SECOND_LEVEL_YARDS_RANGE,
    "team.off_open_field_yards": _OPEN_FIELD_YARDS_RANGE,
    "team.def_open_field_yards": _OPEN_FIELD_YARDS_RANGE,
    "player.yards_per_punt": _TEAM_YARDS_AVERAGE_RANGE,
    "player.passing_yards_per_attempt": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.rushing_yards_per_carry": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.receiving_yards_per_reception": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.kick_return_average": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.punt_return_average": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.interception_return_average": _PLAYER_YARDS_AVERAGE_RANGE,
    # Longest play of a season.
    "player.rushing_long": _LONGEST_PLAY_RANGE,
    "player.receiving_long": _LONGEST_PLAY_RANGE,
    "player.field_goal_long": _LONGEST_FIELD_GOAL_RANGE,
    "player.punting_long": _LONGEST_KICK_RANGE,
    "player.kick_return_long": _LONGEST_PLAY_RANGE,
    "player.punt_return_long": _LONGEST_PLAY_RANGE,
}


# Season totals, per-play averages and field position, grouped by family.
# Bounds sit about 1.5x above a record or realistic maximum so a duplicated or
# season-versus-career value fails while a great season does not.
_GROUPED_RANGES: tuple[tuple[tuple[float, float], tuple[str, ...]], ...] = (
    # Player return and defensive touchdowns in a season.
    (
        (0, 15),
        (
            "player.defensive_tds",
            "player.interception_return_tds",
            "player.kick_return_tds",
            "player.punt_return_tds",
        ),
    ),
    # Player takeaways and giveaways; a record season is about a dozen.
    (
        (0, 20),
        (
            "player.interceptions",
            "player.fumbles_recovered",
            "player.fumbles_lost",
        ),
    ),
    # Player fumbles, which include those the offense recovers.
    ((0, 30), ("player.fumbles",)),
    # Player sacks, touchbacks and receiving touchdowns.
    (
        (0, 60),
        (
            "player.punt_touchbacks",
            "player.sacks",
            "player.receiving_tds",
        ),
    ),
    # Player field goals; the season record for makes is in the mid 30s.
    ((0, 50), ("player.field_goals_made",)),
    ((0, 60), ("player.field_goals_attempted",)),
    # Player tackles for loss, passes defended and interceptions thrown.
    (
        (0, 50),
        (
            "player.tackles_for_loss",
            "player.passes_defended",
            "player.passing_interceptions",
        ),
    ),
    # Player rushing touchdowns.
    ((0, 60), ("player.rushing_tds",)),
    # Player passing touchdowns, returns, hurries and punts inside the 20.
    (
        (0, 150),
        (
            "player.punts_inside_20",
            "player.kick_returns",
            "player.punt_returns",
            "player.passing_tds",
            "player.qb_hurries",
        ),
    ),
    # Player extra points and punts.
    (
        (0, 200),
        (
            "player.extra_points_made",
            "player.extra_points_attempted",
            "player.punts",
        ),
    ),
    # Player solo tackles and receptions.
    (
        (0, 300),
        (
            "player.solo_tackles",
            "player.receiving_receptions",
        ),
    ),
    # Player total tackles.
    ((0, 400), ("player.tackles",)),
    # Player carries.
    ((0, 800), ("player.rushing_carries",)),
    # Player pass completions.
    ((0, 900), ("player.passing_completions",)),
    # Player pass attempts.
    ((0, 1300), ("player.passing_attempts",)),
    # Player return yardage.
    ((-50, 750), ("player.interception_return_yards",)),
    # Player punt return yardage.
    ((-100, 1800), ("player.punt_return_yards",)),
    # Player kick return yardage.
    ((-50, 3300), ("player.kick_return_yards",)),
    # Player receiving yardage.
    ((-100, 4000), ("player.receiving_yards",)),
    # Player rushing yardage; sacks count against a quarterback.
    ((-400, 5000), ("player.rushing_yards",)),
    # Player punting yardage.
    ((-20, 9000), ("player.punting_yards",)),
    # Player passing yardage.
    ((-100, 10000), ("player.passing_yards",)),
    # Games in a season, with room for a playoff run.
    ((0, 20), ("team.games",)),
    # Team return and defensive touchdowns.
    (
        (0, 30),
        (
            "team.defensive_tds",
            "team.interception_tds",
            "team.kick_return_tds",
            "team.punt_return_tds",
            "team.opp_interception_tds",
            "team.opp_kick_return_tds",
            "team.opp_punt_return_tds",
        ),
    ),
    # Team interceptions, fumbles and fourth-down conversions.
    (
        (0, 80),
        (
            "team.interceptions",
            "team.interceptions_thrown",
            "team.fumbles_lost",
            "team.fumbles_recovered",
            "team.fourth_down_conversions",
            "team.opp_interceptions",
            "team.opp_interceptions_thrown",
            "team.opp_fumbles_lost",
            "team.opp_fumbles_recovered",
            "team.opp_fourth_down_conversions",
        ),
    ),
    # Team turnovers, fourth downs, sacks and scoring touchdowns.
    (
        (0, 135),
        (
            "team.fumbles",
            "team.sacks",
            "team.sacks_allowed",
            "team.passing_tds",
            "team.passing_tds_allowed",
            "team.rushing_tds",
            "team.rushing_tds_allowed",
            "team.turnovers_lost",
            "team.opp_turnovers_lost",
            "team.fourth_downs",
            "team.opp_fourth_downs",
        ),
    ),
    # Team returns and scoring opportunities.
    (
        (0, 260),
        (
            "team.kick_returns",
            "team.punt_returns",
            "team.opp_kick_returns",
            "team.opp_punt_returns",
            "team.off_scoring_opportunities",
            "team.def_scoring_opportunities",
        ),
    ),
    # Team penalties, tackles for loss, hurries, third-down conversions and havoc events.
    (
        (0, 375),
        (
            "team.passes_deflected",
            "team.qb_hurries",
            "team.off_havoc_db_events",
            "team.def_havoc_db_events",
            "team.off_havoc_front_seven_events",
            "team.def_havoc_front_seven_events",
            "team.penalties",
            "team.tackles_for_loss",
            "team.third_down_conversions",
            "team.opp_penalties",
            "team.opp_tackles_for_loss",
            "team.opp_third_down_conversions",
        ),
    ),
    # Team drives, third downs and havoc events.
    (
        (0, 525),
        (
            "team.off_drives",
            "team.def_drives",
            "team.off_havoc_events",
            "team.def_havoc_events",
            "team.third_downs",
            "team.opp_third_downs",
        ),
    ),
    # Team first downs.
    (
        (0, 800),
        (
            "team.first_downs",
            "team.first_downs_allowed",
        ),
    ),
    # Team pass completions.
    (
        (0, 1000),
        (
            "team.pass_completions",
            "team.opp_pass_completions",
        ),
    ),
    # Team attempts and successful plays.
    (
        (0, 1600),
        (
            "team.pass_attempts",
            "team.rushing_attempts",
            "team.opp_pass_attempts",
            "team.opp_rushing_attempts",
            "team.off_successful_plays",
            "team.def_successful_plays",
        ),
    ),
    # Team plays and tackles.
    (
        (0, 2600),
        (
            "team.off_plays",
            "team.def_plays",
            "team.tackles",
        ),
    ),
    # Team interception return yardage.
    (
        (-50, 1200),
        (
            "team.interception_return_yards",
            "team.opp_interception_return_yards",
        ),
    ),
    # Team punt return yardage.
    (
        (-100, 2200),
        (
            "team.punt_return_yards",
            "team.opp_punt_return_yards",
        ),
    ),
    # Team penalty yardage and second-level yardage totals.
    (
        (0, 3000),
        (
            "team.penalty_yards",
            "team.opp_penalty_yards",
            "team.off_second_level_yards_total",
            "team.def_second_level_yards_total",
        ),
    ),
    # Team kick return yardage.
    (
        (-50, 3500),
        (
            "team.kick_return_yards",
            "team.opp_kick_return_yards",
        ),
    ),
    # Team open-field yardage totals.
    (
        (0, 5200),
        (
            "team.off_open_field_yards_total",
            "team.def_open_field_yards_total",
        ),
    ),
    # Team line yardage totals; losses count against a team.
    (
        (-500, 6800),
        (
            "team.off_line_yards_total",
            "team.def_line_yards_total",
        ),
    ),
    # Team passing and rushing yardage, for and against.
    (
        (-500, 11000),
        (
            "team.passing_yards",
            "team.passing_yards_allowed",
            "team.rushing_yards",
            "team.rushing_yards_allowed",
        ),
    ),
    # Team total yardage, for and against.
    (
        (-500, 16000),
        (
            "team.total_yards",
            "team.total_yards_allowed",
        ),
    ),
    # Seconds of possession in a season, at most about 41,000 for one team.
    (
        (0, 50000),
        (
            "team.possession_time",
            "team.opp_possession_time",
        ),
    ),
    # Per-play PPA of a season; a single game rarely passes +-2.
    (
        (-2, 2),
        (
            "team.off_ppa",
            "team.off_standard_downs_ppa",
            "team.off_passing_downs_ppa",
            "team.off_rushing_ppa",
            "team.off_passing_ppa",
            "team.def_ppa",
            "team.def_standard_downs_ppa",
            "team.def_passing_downs_ppa",
            "team.def_rushing_ppa",
            "team.def_passing_ppa",
        ),
    ),
    # Average predicted points of starting field position.
    (
        (-3, 5),
        (
            "team.off_avg_predicted_points",
            "team.def_avg_predicted_points",
        ),
    ),
    # Explosiveness is the PPA of successful plays only, so never negative.
    (
        (0, 5),
        (
            "team.off_explosiveness",
            "team.off_standard_downs_explosiveness",
            "team.off_passing_downs_explosiveness",
            "team.off_rushing_explosiveness",
            "team.off_passing_explosiveness",
            "team.def_explosiveness",
            "team.def_standard_downs_explosiveness",
            "team.def_passing_downs_explosiveness",
            "team.def_rushing_explosiveness",
            "team.def_passing_explosiveness",
        ),
    ),
    # Average starting field position in CFBD's yards-to-goal convention.
    (
        (45, 90),
        (
            "team.off_avg_field_position",
            "team.def_avg_field_position",
        ),
    ),
)


def _add_grouped_ranges() -> None:
    """Add every grouped range to ``KEY_RANGES``, refusing a key set twice."""
    for bounds, keys in _GROUPED_RANGES:
        for key in keys:
            if key in KEY_RANGES:
                raise ValueError(f"{key} has more than one range")
            KEY_RANGES[key] = bounds


_add_grouped_ranges()


def range_for(unit: str, key: str | None = None) -> tuple[float, float]:
    """Return the inclusive (low, high) range for a stat.

    A range registered for ``key`` takes precedence over the range for ``unit``.
    """
    if key is not None and key in KEY_RANGES:
        return KEY_RANGES[key]
    return RANGES[unit]


def out_of_range(unit: str, value: float, key: str | None = None) -> bool:
    """Return whether ``value`` is not finite or lies outside its allowed range.

    A range registered for ``key`` takes precedence over the range for ``unit``.
    """
    if not math.isfinite(value):
        return True
    low, high = range_for(unit, key)
    return not low <= value <= high
