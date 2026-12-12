"""The category tabs of the team leaderboard and the stats each one shows.

Each tab lists its stats by key, in display order. The first ``headline`` stats
are the sortable columns; the rest sit in each row's drawer on small screens.
Every listed stat can be picked as the sort stat in the page's filter bar.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class LeaderboardTab:
    """One category tab: its URL slug, label, headline stats and extra stats."""

    slug: str
    label: str
    headline: tuple[str, ...]
    more: tuple[str, ...]

    @property
    def stat_keys(self) -> tuple[str, ...]:
        """Return every stat of the tab, headline first."""
        return (*self.headline, *self.more)


TABS: tuple[LeaderboardTab, ...] = (
    LeaderboardTab(
        slug="offense",
        label="Offense",
        headline=(
            "team.total_yards_per_game",
            "team.yards_per_play",
            "team.passing_yards_per_game",
            "team.rushing_yards_per_game",
        ),
        more=(
            "team.total_yards",
            "team.passing_yards",
            "team.rushing_yards",
            "team.passing_tds",
            "team.rushing_tds",
            "team.first_downs",
            "team.off_points_per_opportunity",
            "team.net_line_yards",
        ),
    ),
    LeaderboardTab(
        slug="defense",
        label="Defense",
        headline=(
            "team.total_yards_allowed_per_game",
            "team.yards_per_play_allowed",
            "team.passing_yards_allowed_per_game",
            "team.rushing_yards_allowed_per_game",
        ),
        more=(
            "team.total_yards_allowed",
            "team.passing_yards_allowed",
            "team.rushing_yards_allowed",
            "team.sacks",
            "team.sacks_per_game",
            "team.tackles_for_loss",
            "team.passes_deflected",
            "team.interceptions",
            "team.fumbles_recovered",
            "team.def_points_per_opportunity",
            "team.def_havoc_total",
        ),
    ),
    LeaderboardTab(
        slug="special-teams",
        label="Special teams",
        headline=(
            "team.kick_return_yards",
            "team.kick_return_average",
            "team.kick_returns",
            "team.punt_return_yards",
            "team.punt_return_average",
            "team.punt_returns",
        ),
        more=("team.kick_return_tds", "team.punt_return_tds"),
    ),
    LeaderboardTab(
        slug="efficiency",
        label="Efficiency",
        headline=(
            "team.off_ppa",
            "team.def_ppa",
            "team.off_success_rate",
            "team.def_success_rate",
        ),
        more=(
            "team.off_explosiveness",
            "team.def_explosiveness",
            "team.net_ppa",
            "team.net_success_rate",
            "team.net_explosiveness",
            "team.net_havoc",
            "team.net_yards_per_play",
            "team.third_down_rate",
            "team.off_standard_downs_success_rate",
            "team.off_passing_downs_success_rate",
            "team.turnover_margin_per_game",
        ),
    ),
    LeaderboardTab(
        slug="scoring",
        label="Scoring",
        headline=(
            "team.scoring_margin",
            "team.points_per_game",
            "team.points_allowed_per_game",
        ),
        more=(),
    ),
    LeaderboardTab(
        slug="record",
        label="Record",
        headline=(
            "team.win_pct",
            "team.wins",
            "team.losses",
            "team.strength_of_schedule",
        ),
        more=("team.conference_strength",),
    ),
)

DEFAULT_TAB = TABS[0]


def get_tab(slug: str | None) -> LeaderboardTab:
    """Return the tab with ``slug``, or the first tab when it is unknown."""
    return next((tab for tab in TABS if tab.slug == slug), DEFAULT_TAB)


PLAYER_TABS: tuple[LeaderboardTab, ...] = (
    LeaderboardTab(
        slug="passing",
        label="Passing",
        headline=(
            "player.passing_yards",
            "player.passing_tds",
            "player.passing_completion_pct",
            "player.passing_yards_per_attempt",
        ),
        more=(
            "player.passing_attempts",
            "player.passing_completions",
            "player.passing_interceptions",
        ),
    ),
    LeaderboardTab(
        slug="rushing",
        label="Rushing",
        headline=(
            "player.rushing_yards",
            "player.rushing_tds",
            "player.rushing_yards_per_carry",
            "player.rushing_carries",
        ),
        more=("player.rushing_long",),
    ),
    LeaderboardTab(
        slug="receiving",
        label="Receiving",
        headline=(
            "player.receiving_yards",
            "player.receiving_receptions",
            "player.receiving_tds",
            "player.receiving_yards_per_reception",
        ),
        more=("player.receiving_long",),
    ),
    LeaderboardTab(
        slug="defense",
        label="Defense",
        headline=(
            "player.tackles",
            "player.sacks",
            "player.tackles_for_loss",
            "player.interceptions",
        ),
        more=(
            "player.solo_tackles",
            "player.qb_hurries",
            "player.passes_defended",
            "player.defensive_tds",
            "player.fumbles_recovered",
            "player.interception_return_yards",
            "player.interception_return_tds",
        ),
    ),
    LeaderboardTab(
        slug="kicking",
        label="Kicking",
        headline=(
            "player.field_goals_made",
            "player.field_goal_pct",
            "player.kicking_points",
            "player.extra_points_made",
        ),
        more=(
            "player.field_goals_attempted",
            "player.field_goal_long",
            "player.extra_points_attempted",
        ),
    ),
    LeaderboardTab(
        slug="punting",
        label="Punting",
        headline=(
            "player.yards_per_punt",
            "player.punts",
            "player.punting_yards",
            "player.punts_inside_20",
        ),
        more=("player.punting_long", "player.punt_touchbacks"),
    ),
    LeaderboardTab(
        slug="returns",
        label="Returns",
        headline=(
            "player.kick_return_yards",
            "player.kick_return_average",
            "player.punt_return_yards",
            "player.punt_return_average",
        ),
        more=(
            "player.kick_returns",
            "player.punt_returns",
            "player.kick_return_tds",
            "player.punt_return_tds",
        ),
    ),
)

# The tab a position starts on when the URL names none, so a quarterback sees
# passing stats first. CFBD position codes; anything else starts on passing.
POSITION_TABS: dict[str, str] = {
    "QB": "passing",
    "RB": "rushing",
    "FB": "rushing",
    "WR": "receiving",
    "TE": "receiving",
    "DL": "defense",
    "DE": "defense",
    "DT": "defense",
    "NT": "defense",
    "EDGE": "defense",
    "LB": "defense",
    "ILB": "defense",
    "OLB": "defense",
    "DB": "defense",
    "CB": "defense",
    "S": "defense",
    "FS": "defense",
    "SS": "defense",
    "K": "kicking",
    "PK": "kicking",
    "P": "punting",
    "KR": "returns",
    "PR": "returns",
}


def get_player_tab(slug: str | None, position: str | None = None) -> LeaderboardTab:
    """Return the player tab for ``slug``, else the one ``position`` starts on.

    An unknown or missing slug with no known position gives the first tab.
    """
    by_slug = {tab.slug: tab for tab in PLAYER_TABS}
    if slug in by_slug:
        return by_slug[str(slug)]
    return by_slug.get(POSITION_TABS.get(position or "", ""), PLAYER_TABS[0])
