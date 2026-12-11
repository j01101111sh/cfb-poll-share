"""The game-filter options shared by the weighted and formula builders."""

from typing import Any

from django import forms

from rankings.models import RankingConfig

GAME_FILTER_FIELDS = ("fbs_opponents_only", "last_n_games", "last_n_reach_back")


class GameFilterFormMixin(forms.ModelForm[RankingConfig]):
    """Label the FBS-only and last-N fields and make them optional.

    A form that leaves them out keeps the model defaults (every game counts), so
    a ranking saved before these options existed is unchanged. The model's
    ``clean`` explains the combinations that are not allowed.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Label the three fields and make them optional."""
        super().__init__(*args, **kwargs)
        for name in GAME_FILTER_FIELDS:
            self.fields[name].required = False
        self.fields["fbs_opponents_only"].label = "Games against FBS opponents only"
        self.fields["last_n_games"].label = "Each team's last N games"
        self.fields[
            "last_n_reach_back"
        ].label = "Reach into last year's games if a team has fewer than N"
