"""The opponent-adjustment options shared by the builders (ADR 0017)."""

from typing import Any

from django import forms

from rankings.models import RankingConfig

ADJUST_FIELDS = ("adjust_penalty", "adjust_home_field")


class AdjustmentFormMixin(forms.ModelForm[RankingConfig]):
    """Label the adjustment options; a form that leaves them out keeps the defaults."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Make both fields optional and name them."""
        super().__init__(*args, **kwargs)
        for name in ADJUST_FIELDS:
            self.fields[name].required = False
        self.fields["adjust_penalty"].label = "Adjustment penalty (games)"
        self.fields["adjust_home_field"].label = "Home-field term"
        self.fields["adjust_penalty"].widget.attrs.update(step="any")
