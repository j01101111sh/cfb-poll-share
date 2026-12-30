"""Keep ``RankingConfig.config_hash`` current when components change."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from rankings.models import ManualRankingEntry, RankingComponent, RankingConfig
from rankings.services.config_hash import refresh_config_hash, rows_being_replaced


@receiver(post_save, sender=RankingComponent)
@receiver(post_delete, sender=RankingComponent)
@receiver(post_save, sender=ManualRankingEntry)
@receiver(post_delete, sender=ManualRankingEntry)
def component_changed(
    sender: type[RankingComponent | ManualRankingEntry],
    instance: RankingComponent | ManualRankingEntry,
    **kwargs: object,
) -> None:
    """Refresh the parent's hash after a component or manual entry changes."""
    if rows_being_replaced():
        return
    # The parent may already be gone when a config delete cascades here.
    config = RankingConfig.objects.filter(pk=instance.config_id).first()
    if config is not None:
        refresh_config_hash(config)
