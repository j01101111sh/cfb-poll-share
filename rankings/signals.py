"""Keep ``RankingConfig.config_hash`` current when components change."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from rankings.models import RankingComponent, RankingConfig
from rankings.services.config_hash import refresh_config_hash


@receiver(post_save, sender=RankingComponent)
@receiver(post_delete, sender=RankingComponent)
def component_changed(
    sender: type[RankingComponent], instance: RankingComponent, **kwargs: object
) -> None:
    """Refresh the parent's hash after a component is saved or deleted."""
    # The parent may already be gone when a config delete cascades here.
    config = RankingConfig.objects.filter(pk=instance.config_id).first()
    if config is not None:
        refresh_config_hash(config)
