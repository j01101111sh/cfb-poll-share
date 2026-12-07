"""A model's versions: the lineage shown on its page."""

from django.db.models import Max

from predictions.models import PredictiveModel


def versions_of(model: PredictiveModel) -> list[PredictiveModel]:
    """Return every version sharing ``model``'s base slug, oldest first."""
    return list(
        PredictiveModel.objects.filter(base_slug=model.base_slug)
        .select_related("parent")
        .order_by("version")
    )


def next_version_number(model: PredictiveModel) -> int:
    """Return the version number a fork of ``model`` would get now."""
    top = PredictiveModel.objects.filter(base_slug=model.base_slug).aggregate(
        top=Max("version")
    )["top"]
    return int(top or 0) + 1
