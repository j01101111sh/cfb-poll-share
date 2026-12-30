"""Forking: an owned copy of someone else's ranking."""

import logging

from django.db import transaction

from accounts.models import User
from rankings.models import (
    ConsensusSource,
    ManualRankingEntry,
    PointsRule,
    RankingComponent,
    RankingConfig,
    RankingStage,
    StageTerm,
    Visibility,
)
from rankings.services.access import require_view

logger = logging.getLogger(__name__)


def _copy_stages(source: RankingConfig, fork: RankingConfig) -> None:
    """Copy a multi-step ranking's stages and terms, pointing inputs at the copies."""
    copies: dict[int, RankingStage] = {}
    for stage in source.stages.prefetch_related("terms"):
        copy = RankingStage.objects.create(
            config=fork, position=stage.position, name=stage.name, formula=stage.formula
        )
        copies[stage.pk] = copy
        StageTerm.objects.bulk_create(
            StageTerm(
                stage=copy,
                position=t.position,
                stat_id=t.stat_id,
                # Inputs always point at earlier stages, which are copied already.
                input_stage=copies[t.input_stage_id]
                if t.input_stage_id is not None
                else None,
                weight=t.weight,
            )
            for t in stage.terms.all()
        )


def fork_ranking(user: User, source: RankingConfig) -> RankingConfig:
    """Copy ``source`` and its components (or its order, its points rules, or its stages) into a new ranking owned by ``user``.

    The fork records ``forked_from`` and starts ``link_only`` so it is private
    until its new owner publishes it. Because every scoring option is copied,
    the fork's ``config_hash`` equals the source's until it is edited.

    Raises:
        PermissionDenied: If ``user`` may not open ``source``.
    """
    require_view(user, source)
    with transaction.atomic():
        fork = RankingConfig.objects.create(
            owner=user,
            title=source.title,
            season=source.season,
            cohort=source.cohort,
            conference=source.conference,
            normalization=source.normalization,
            missing_policy=source.missing_policy,
            formula=source.formula,
            prior_mode=source.prior_mode,
            prior_weight=source.prior_weight,
            prior_decay_games=source.prior_decay_games,
            recency_half_life_weeks=source.recency_half_life_weeks,
            fbs_opponents_only=source.fbs_opponents_only,
            last_n_games=source.last_n_games,
            last_n_reach_back=source.last_n_reach_back,
            adjust_penalty=source.adjust_penalty,
            adjust_home_field=source.adjust_home_field,
            visibility=Visibility.LINK_ONLY,
            mode=source.mode,
            week_season_type=source.week_season_type,
            week=source.week,
            forked_from=source,
            adjusted_from=source.adjusted_from,
            combine_method=source.combine_method,
            unranked_rule=source.unranked_rule,
            max_move=source.max_move,
            aggregation=source.aggregation,
            stage_pass=source.stage_pass,
        )
        # ``bulk_create`` skips signals, so refresh the hash once afterwards.
        RankingComponent.objects.bulk_create(
            RankingComponent(config=fork, stat_id=c.stat_id, weight=c.weight)
            for c in source.components.all()
        )
        PointsRule.objects.bulk_create(
            PointsRule(
                config=fork,
                position=r.position,
                kind=r.kind,
                stat_id=r.stat_id,
                comparison=r.comparison,
                threshold=r.threshold,
                margin_min=r.margin_min,
                margin_max=r.margin_max,
                tier=r.tier,
                result=r.result,
                opponent_winning_record=r.opponent_winning_record,
                opponent_group=r.opponent_group,
                opponent_conference_id=r.opponent_conference_id,
                opponent_level=r.opponent_level,
                opponent_poll=r.opponent_poll,
                opponent_rank=r.opponent_rank,
                opponent_strength=r.opponent_strength,
                opponent_strength_level=r.opponent_strength_level,
                venue=r.venue,
                close_loss_margin=r.close_loss_margin,
                points=r.points,
            )
            for r in source.points_rules.all()
        )
        ManualRankingEntry.objects.bulk_create(
            ManualRankingEntry(
                config=fork,
                team_id=e.team_id,
                position=e.position,
                note=e.note,
                computed_rank=e.computed_rank,
                pinned=e.pinned,
            )
            for e in source.manual_entries.all()
        )
        ConsensusSource.objects.bulk_create(
            ConsensusSource(
                config=fork,
                kind=s.kind,
                poll_type=s.poll_type,
                source_id=s.source_id,
                source_title=s.source_title,
                rating_system=s.rating_system,
                weight=s.weight,
            )
            for s in source.consensus_sources.all()
        )
        _copy_stages(source, fork)
        fork.save()
    logger.info("Ranking %s forked from %s by user %s", fork.pk, source.pk, user.pk)
    return fork
