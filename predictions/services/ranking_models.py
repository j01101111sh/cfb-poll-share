"""The predictive models built from a ranking, as the ranking page lists them.

Any signed-in member may open a model by its link, but ``link_only`` models stay
out of lists (see ``predictions/services/access.py``). So the list holds the
``instance_public`` models plus the viewer's own, whatever their visibility.
"""

from dataclasses import dataclass

from django.db.models import F, Q

from accounts.services.member_names import member_name
from predictions.models import PredictiveModel
from rankings.models import RankingConfig, Visibility
from rankings.services.access import Actor


@dataclass(frozen=True, slots=True)
class SourceModelRow:
    """One model built from a ranking, ready to show."""

    model: PredictiveModel
    owner_name: str

    @property
    def state(self) -> str:
        """Return ``Retired``, ``Locked`` or ``Not locked yet``."""
        if self.model.retired_at is not None:
            return "Retired"
        return "Locked" if self.model.is_locked else "Not locked yet"


def models_from_ranking(user: Actor, config: RankingConfig) -> list[SourceModelRow]:
    """Return the models whose source is ``config`` that ``user`` may see listed.

    Live models come first, newest first; retired ones follow. An anonymous
    viewer sees none. The owner is fetched with each model, so this is one query.
    """
    if user is None or not user.is_authenticated or not user.is_active:
        return []
    models = (
        PredictiveModel.objects.filter(source_ranking=config)
        .filter(Q(visibility=Visibility.INSTANCE_PUBLIC) | Q(owner_id=user.pk))
        .select_related("owner")
        .order_by(F("retired_at").asc(nulls_first=True), "-created_at", "-pk")
    )
    return [SourceModelRow(model, member_name(model.owner)) for model in models]
