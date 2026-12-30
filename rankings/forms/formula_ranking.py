"""The form of the formula builder: options plus the formula text."""

from typing import Any

from django import forms

from rankings.forms.adjustment import ADJUST_FIELDS, AdjustmentFormMixin
from rankings.forms.game_filter import GAME_FILTER_FIELDS, GameFilterFormMixin
from rankings.forms.prior_season import PRIOR_FIELDS, PriorSeasonFormMixin
from rankings.models import RankingConfig
from rankings.models.ranking_config import MAX_FORMULA_LENGTH
from rankings.services.formula import FormulaError
from rankings.services.formula_builder import validate_formula
from stats.models import Season


class FormulaRankingForm(
    AdjustmentFormMixin, GameFilterFormMixin, PriorSeasonFormMixin
):
    """Title, season, cohort, missing-value setting, formula and visibility."""

    class Meta:
        """Form options."""

        model = RankingConfig
        fields = (
            "title",
            "season",
            "cohort",
            "conference",
            "missing_policy",
            "formula",
            *PRIOR_FIELDS,
            *GAME_FILTER_FIELDS,
            *ADJUST_FIELDS,
            "visibility",
        )
        labels = {"missing_policy": "Missing values"}  # noqa: RUF012  # Django Meta convention
        widgets = {  # noqa: RUF012  # Django Meta convention
            "formula": forms.Textarea(
                attrs={
                    "rows": 4,
                    "maxlength": MAX_FORMULA_LENGTH,
                    "spellcheck": "false",
                    "autocapitalize": "off",
                    "autocomplete": "off",
                    "class": "font-mono",
                }
            )
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Label the blank choices, order seasons newest first and require the formula."""
        super().__init__(*args, **kwargs)
        season = self.fields["season"]
        if isinstance(season, forms.ModelChoiceField):
            season.queryset = Season.objects.order_by("-year")
            season.empty_label = "Current season"
        conference = self.fields["conference"]
        if (
            isinstance(conference, forms.ModelChoiceField)
            and conference.queryset is not None
        ):
            conference.empty_label = "Not used"
            conference.queryset = conference.queryset.order_by("name")
        self.fields["formula"].required = True
        self.fields["formula"].help_text = (
            "Stats, numbers, + - * /, brackets and abs, min, max, log, sqrt. "
            "Higher scores rank higher."
        )

    def clean_formula(self) -> str:
        """Return the formula text, or explain why it cannot be used."""
        text = str(self.cleaned_data["formula"]).strip()
        try:
            validate_formula(text)
        except FormulaError as error:
            raise forms.ValidationError(str(error)) from error
        return text
