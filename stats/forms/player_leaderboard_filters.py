"""The filter bar of the player leaderboard page."""

from django import forms

from stats.forms.team_leaderboard_filters import TeamLeaderboardFilterForm


class PlayerLeaderboardFilterForm(TeamLeaderboardFilterForm):
    """The team filters plus a position.

    Position choices come from the season's data, so the page service fills
    them in. The minimum's label and the show-all label say players, not teams.
    """

    position = forms.ChoiceField(label="Position", required=False)
    show_all = forms.BooleanField(
        label="Show players below the minimum", required=False
    )

    def __init__(self, *, initial: dict[str, object] | None = None) -> None:
        """Put the position next to the season, where people look for it."""
        super().__init__(initial=initial)
        del self.fields["q"]  # Team search is for the team board only.
        self.order_fields(
            [
                "category",
                "season",
                "position",
                "conference",
                "division",
                "stat",
                "minimum",
                "show_all",
            ]
        )
