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
            "team.kick_returns",
            "team.punt_return_yards",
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
            "team.third_down_rate",
            "team.off_standard_downs_success_rate",
            "team.off_passing_downs_success_rate",
            "team.turnover_margin_per_game",
        ),
    ),
)

DEFAULT_TAB = TABS[0]


def get_tab(slug: str | None) -> LeaderboardTab:
    """Return the tab with ``slug``, or the first tab when it is unknown."""
    return next((tab for tab in TABS if tab.slug == slug), DEFAULT_TAB)
