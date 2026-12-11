"""The prior-season option shared by the weighted and formula builders."""

from decimal import Decimal
from typing import Any, override

from django import forms

from rankings.models import PriorMode, RankingConfig

# The recency half-life rides with the prior-season fields: both change how a
# ranking weights games over time, and the builders show them together.
PRIOR_FIELDS = (
    "prior_mode",
    "prior_weight",
    "prior_decay_games",
    "recency_half_life_weeks",
)


class PriorSeasonFormMixin(forms.ModelForm[RankingConfig]):
    """Make the prior-season fields optional and check them against the mode.

    A form that leaves them out keeps the model defaults, so a ranking with no
    prior season is saved as before. The weight is read by ``fixed`` and
    ``decaying``, and the number of games only by ``decaying``.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Make the four fields optional so an older form post still saves."""
        super().__init__(*args, **kwargs)
        for name in PRIOR_FIELDS:
            self.fields[name].required = False
        self.fields["prior_mode"].label = "Prior-year stats"
        self.fields["prior_weight"].label = "Prior weight"
        self.fields["prior_decay_games"].label = "Fades out after (games)"
        self.fields["recency_half_life_weeks"].label = "Recency half-life (weeks)"

    @override
    def clean(self) -> dict[str, Any]:
        """Fill blank values from the model defaults and check the mode's inputs."""
        cleaned = super().clean() or {}
        mode = cleaned.get("prior_mode") or PriorMode.OFF
        cleaned["prior_mode"] = mode
        if cleaned.get("prior_weight") is None:
            cleaned["prior_weight"] = Decimal("0.50")
        if cleaned.get("prior_decay_games") is None:
            cleaned["prior_decay_games"] = 6
        if mode in (PriorMode.FIXED, PriorMode.DECAYING) and not (
            Decimal("0.01") <= cleaned["prior_weight"] <= 1
        ):
            self.add_error("prior_weight", "Use a weight from 0.01 to 1.")
        return cleaned
