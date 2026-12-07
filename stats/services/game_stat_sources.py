"""Which CFBD box-score fields feed which stat definitions.

``/games/teams`` and ``/games/players`` name each stat by category, and send
every value as text. A stat measures the same thing in a game as over a season,
so these maps point at the keys already seeded from the definitions file, and a
game's fact rows read like a season's. A field absent from the maps is logged by
the sync, not stored. Averages and percentages are left out on purpose: they are
not additive, and derive from the counts that are stored.

A value that is a pair, such as ``"12-20"`` completions and attempts, names two
keys and splits in order.
"""

type Target = str | tuple[str, str]

# ``/games/teams``: category -> definition key (or keys, for a pair).
TEAM_GAME_STATS: dict[str, Target] = {
    "totalYards": "team.total_yards",
    "netPassingYards": "team.passing_yards",
    "rushingYards": "team.rushing_yards",
    "passingTDs": "team.passing_tds",
    "rushingTDs": "team.rushing_tds",
    "rushingAttempts": "team.rushing_attempts",
    "completionAttempts": ("team.pass_completions", "team.pass_attempts"),
    "firstDowns": "team.first_downs",
    "thirdDownEff": ("team.third_down_conversions", "team.third_downs"),
    "fourthDownEff": ("team.fourth_down_conversions", "team.fourth_downs"),
    "totalPenaltiesYards": ("team.penalties", "team.penalty_yards"),
    "possessionTime": "team.possession_time",
    "turnovers": "team.turnovers_lost",
    "fumblesLost": "team.fumbles_lost",
    "fumblesRecovered": "team.fumbles_recovered",
    "passesIntercepted": "team.interceptions_thrown",
    "interceptions": "team.interceptions",
    "sacks": "team.sacks",
    "tacklesForLoss": "team.tackles_for_loss",
    "passesDeflected": "team.passes_deflected",
    "kickingPoints": "team.kicking_points",
    "kickReturns": "team.kick_returns",
    "kickReturnYards": "team.kick_return_yards",
    "kickReturnTDs": "team.kick_return_tds",
    "puntReturns": "team.punt_returns",
    "puntReturnYards": "team.punt_return_yards",
    "puntReturnTDs": "team.punt_return_tds",
    "defensiveTDs": "team.defensive_tds",
    "interceptionTDs": "team.interception_tds",
    "interceptionYards": "team.interception_return_yards",
    "qbHurries": "team.qb_hurries",
    "tackles": "team.tackles",
    "totalFumbles": "team.fumbles",
}

# ``/games/teams`` categories left out on purpose: per-play averages that derive
# from stored counts. Not logged as unmapped, so a warning means a new field.
IGNORED_TEAM_GAME_FIELDS: frozenset[str] = frozenset(
    {"yardsPerPass", "yardsPerRushAttempt"}
)

# ``/games/players``: (category, type) -> definition key (or keys).
PLAYER_GAME_STATS: dict[tuple[str, str], Target] = {
    ("passing", "C/ATT"): ("player.passing_completions", "player.passing_attempts"),
    ("passing", "YDS"): "player.passing_yards",
    ("passing", "TD"): "player.passing_tds",
    ("passing", "INT"): "player.passing_interceptions",
    ("rushing", "CAR"): "player.rushing_carries",
    ("rushing", "YDS"): "player.rushing_yards",
    ("rushing", "TD"): "player.rushing_tds",
    ("rushing", "LONG"): "player.rushing_long",
    ("receiving", "REC"): "player.receiving_receptions",
    ("receiving", "YDS"): "player.receiving_yards",
    ("receiving", "TD"): "player.receiving_tds",
    ("receiving", "LONG"): "player.receiving_long",
    ("defensive", "TOT"): "player.tackles",
    ("defensive", "SOLO"): "player.solo_tackles",
    ("defensive", "TFL"): "player.tackles_for_loss",
    ("defensive", "SACKS"): "player.sacks",
    ("defensive", "QB HUR"): "player.qb_hurries",
    ("defensive", "PD"): "player.passes_defended",
    ("defensive", "TD"): "player.defensive_tds",
    ("interceptions", "INT"): "player.interceptions",
    ("interceptions", "YDS"): "player.interception_return_yards",
    ("interceptions", "TD"): "player.interception_return_tds",
    ("fumbles", "FUM"): "player.fumbles",
    ("fumbles", "LOST"): "player.fumbles_lost",
    ("fumbles", "REC"): "player.fumbles_recovered",
    ("kicking", "FG"): ("player.field_goals_made", "player.field_goals_attempted"),
    ("kicking", "LONG"): "player.field_goal_long",
    ("kicking", "XP"): ("player.extra_points_made", "player.extra_points_attempted"),
    ("kicking", "PTS"): "player.kicking_points",
    ("punting", "NO"): "player.punts",
    ("punting", "YDS"): "player.punting_yards",
    ("punting", "LONG"): "player.punting_long",
    ("punting", "TB"): "player.punt_touchbacks",
    ("punting", "In 20"): "player.punts_inside_20",
    ("kickReturns", "NO"): "player.kick_returns",
    ("kickReturns", "YDS"): "player.kick_return_yards",
    ("kickReturns", "TD"): "player.kick_return_tds",
    ("kickReturns", "LONG"): "player.kick_return_long",
    ("puntReturns", "NO"): "player.punt_returns",
    ("puntReturns", "YDS"): "player.punt_return_yards",
    ("puntReturns", "TD"): "player.punt_return_tds",
    ("puntReturns", "LONG"): "player.punt_return_long",
}

# ``/games/players`` types left out on purpose, so they are not logged as
# unmapped: averages and percentages derive from stored counts, and a single
# game's QBR is a rate that cannot be added across games.
IGNORED_PLAYER_GAME_TYPES: frozenset[str] = frozenset({"AVG", "PCT", "QBR"})


def target_keys(target: Target) -> tuple[str, ...]:
    """Return the definition keys a map entry feeds, in order."""
    return (target,) if isinstance(target, str) else target
