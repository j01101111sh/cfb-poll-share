"""Filters for a model's graded game log."""

from django import forms

from predictions.services.game_log import OUTCOME_CHOICES


class GameLogFilterForm(forms.Form):
    """The game log's filters. Every field is optional and a stale value is dropped.

    ``week`` choices are set by the view from the weeks the model has results
    for, as ``<season>-<season_type>-<week>`` so seasons never mix.
    """

    week = forms.ChoiceField(required=False, label="Week", choices=())
    outcome = forms.ChoiceField(required=False, label="Result", choices=OUTCOME_CHOICES)
    close_only = forms.BooleanField(required=False, label="Close games only")
    disagree_only = forms.BooleanField(required=False, label="Vegas disagreements only")

    def __init__(
        self, *args: object, week_choices: list[tuple[str, str]], **kwargs: object
    ) -> None:
        """Set the week choices, with an empty "all weeks" first."""
        super().__init__(*args, **kwargs)  # ty: ignore[invalid-argument-type] -- Form.__init__ takes the standard form arguments
        self.fields["week"].choices = [("", "All weeks"), *week_choices]
