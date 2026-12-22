"""Forms for brackets and the playoff field."""

from collections.abc import Mapping, MutableMapping
from typing import Any, cast

from django import forms
from django.db.models import QuerySet
from django.utils import timezone

from predictions.models import PlayoffField, PlayoffSeed, PredictiveModel
from predictions.services.bracket_formats import BracketFormat
from rankings.models import RankingConfig, Visibility
from stats.models import TeamSeason

DATETIME_FORMAT = "%Y-%m-%dT%H:%M"


class PlayoffFieldForm(forms.Form):
    """Seeds, one team each, and the first kickoff for a playoff field."""

    lock_at = forms.DateTimeField(
        label="First playoff kickoff",
        input_formats=[DATETIME_FORMAT, "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"}, format=DATETIME_FORMAT
        ),
        help_text="Brackets lock, and the field freezes, at this moment.",
    )

    def __init__(
        self,
        fmt: BracketFormat,
        season: int,
        data: Mapping[str, str] | None = None,
        *,
        initial: Mapping[str, Any] | None = None,
    ) -> None:
        """Add one team choice per seed of ``fmt``, limited to ``season``'s teams."""
        super().__init__(
            cast(MutableMapping[str, Any] | None, data),
            initial=cast(MutableMapping[str, Any] | None, initial),
        )
        teams = TeamSeason.objects.filter(season_id=season).select_related("team")
        choices = [("", "Choose a team")] + [
            (str(team.pk), team.team.school)
            for team in sorted(teams, key=lambda item: item.team.school)
        ]
        # The input has no offset, so say which zone it is read in.
        self.fields[
            "lock_at"
        ].label = f"First playoff kickoff ({timezone.get_current_timezone_name()})"
        self.seed_count = fmt.team_count
        for seed in range(1, fmt.team_count + 1):
            bye = " (first-round bye)" if seed in fmt.byes else ""
            self.fields[f"seed_{seed}"] = forms.ChoiceField(
                label=f"Seed {seed}{bye}", choices=choices
            )

    def seeds(self) -> dict[int, int]:
        """Return the cleaned seeds as ``{seed: team season id}``."""
        return {
            seed: int(self.cleaned_data[f"seed_{seed}"])
            for seed in range(1, self.seed_count + 1)
        }

    @staticmethod
    def initial_for(field: PlayoffField) -> dict[str, Any]:
        """Return form initial values from a stored field."""
        initial: dict[str, Any] = {
            f"seed_{seed.seed}": str(seed.team_season_id)
            for seed in PlayoffSeed.objects.filter(field=field)
        }
        initial["lock_at"] = field.lock_at
        return initial


class NewBracketForm(forms.Form):
    """Choose which of the user's models makes the bracket, and name it."""

    model = forms.ModelChoiceField(
        queryset=PredictiveModel.objects.none(), to_field_name="slug", label="Model"
    )
    name = forms.CharField(max_length=120, required=False, label="Bracket name")
    visibility = forms.ChoiceField(
        choices=list(Visibility.choices),
        initial=Visibility.LINK_ONLY,
        label="Who can see it",
    )

    def __init__(
        self,
        models: QuerySet[PredictiveModel],
        data: Mapping[str, str] | None = None,
        *,
        initial: Mapping[str, Any] | None = None,
    ) -> None:
        """Limit the model choice to ``models``."""
        super().__init__(
            cast(MutableMapping[str, Any] | None, data),
            initial=cast(MutableMapping[str, Any] | None, initial),
        )
        cast(
            forms.ModelChoiceField[PredictiveModel], self.fields["model"]
        ).queryset = models


class BracketSettingsForm(forms.Form):
    """Rename a bracket or change who sees it."""

    name = forms.CharField(max_length=120, label="Name")
    visibility = forms.ChoiceField(
        choices=list(Visibility.choices), label="Who can see it"
    )


class WhatIfForm(forms.Form):
    """Pick a ranking to seed a what-if field from."""

    ranking = forms.ModelChoiceField(
        queryset=RankingConfig.objects.none(), to_field_name="slug", label="Ranking"
    )

    def __init__(
        self,
        rankings: QuerySet[RankingConfig],
        data: Mapping[str, str] | None = None,
    ) -> None:
        """Limit the choice to ``rankings``."""
        super().__init__(cast(MutableMapping[str, Any] | None, data))
        cast(
            forms.ModelChoiceField[RankingConfig], self.fields["ranking"]
        ).queryset = rankings
