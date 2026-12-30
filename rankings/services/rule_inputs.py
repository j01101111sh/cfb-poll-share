"""Turn the builder's boxes for a rule's tier and conditions into values, and back.

The builder posts one text value per rule for every name in ``CONDITION_FIELDS``
(blank when unused). Recipe import feeds the same parser.
"""

from collections.abc import Collection, Mapping

from rankings.models.points_rule import (
    DEFAULT_CLOSE_LOSS_MARGIN,
    MAX_CLOSE_LOSS_MARGIN,
    THRESHOLD_COMPARISONS,
    OpponentGroup,
    OpponentLevel,
    ResultCondition,
    Venue,
)
from rankings.services.rule_conditions import RuleConditions
from stats.models import PollType

MAX_TIERS = 10
MAX_POLL_RANK = 25
# A named conference is posted as this followed by its primary key.
CONFERENCE_PREFIX = "c:"
RECORD_WINNING = "winning"
CLOSE_LOSS = "close"

CONDITION_FIELDS = (
    "rule_tier",
    "rule_result",
    "rule_record",
    "rule_opponent",
    "rule_level",
    "rule_poll",
    "rule_rank",
    "rule_strength",
    "rule_strength_level",
    "rule_venue",
    "rule_close",
    "rule_close_margin",
)


def condition_inputs(tier: int | None, conditions: RuleConditions) -> dict[str, str]:
    """Return the text of each box for a saved rule."""
    group = conditions.group
    if group == OpponentGroup.CONFERENCE:
        group = f"{CONFERENCE_PREFIX}{conditions.conference}"
    level = conditions.strength_level
    close = conditions.close_loss
    return {
        "rule_tier": "" if tier is None else str(tier),
        "rule_result": conditions.result,
        "rule_record": RECORD_WINNING if conditions.winning_record else "",
        "rule_opponent": group,
        "rule_level": conditions.level,
        "rule_poll": conditions.poll,
        "rule_rank": "" if conditions.rank is None else str(conditions.rank),
        "rule_strength": conditions.strength,
        "rule_strength_level": "" if level is None else f"{level:g}",
        "rule_venue": conditions.venue,
        "rule_close": "" if close is None else CLOSE_LOSS,
        "rule_close_margin": str(DEFAULT_CLOSE_LOSS_MARGIN if close is None else close),
    }


def _choice(text: str, allowed: Collection[str]) -> str:
    """Return ``text`` if it is one of ``allowed``, else blank."""
    return text if text in allowed else ""


def _whole(text: str, label: str, top: int) -> tuple[int | None, str]:
    """Return ``(number, error)`` for a whole number from 1 to ``top``; blank is None."""
    text = text.strip()
    if not text:
        return None, ""
    if text.isascii() and text.isdigit() and 1 <= int(text) <= top:
        return int(text), ""
    return None, f"{label}: use a whole number from 1 to {top}."


def parse_conditions(
    raw: Mapping[str, str], kind: str, conferences: Mapping[int, str]
) -> tuple[int | None, RuleConditions, list[str]]:
    """Return ``(tier, conditions, problems)`` from a rule's boxes.

    ``conferences`` maps the primary keys that may be named to their names.
    Anything a select cannot post is read as "not set".
    """
    problems: list[str] = []
    tier, error = _whole(raw.get("rule_tier", ""), "Tier", MAX_TIERS)
    problems.append(error)

    group = raw.get("rule_opponent", "")
    conference: int | None = None
    if group.startswith(CONFERENCE_PREFIX):
        key = group.removeprefix(CONFERENCE_PREFIX)
        conference = int(key) if key.isascii() and key.isdigit() else None
        if conference in conferences:
            group = OpponentGroup.CONFERENCE
        else:
            group, conference = "", None
            problems.append("Choose a conference from the list.")
    else:
        group = _choice(group, (OpponentGroup.POWER_4, OpponentGroup.GROUP_OF_5))

    poll = _choice(raw.get("rule_poll", ""), PollType.values)
    rank, error = _whole(raw.get("rule_rank", ""), "Ranked", MAX_POLL_RANK)
    if poll:
        problems.append(
            error or ("Say how high the rank must be." if rank is None else "")
        )
    else:
        rank = None

    strength = _choice(raw.get("rule_strength", ""), tuple(THRESHOLD_COMPARISONS))
    level: float | None = None
    if strength:
        try:
            level = float(raw.get("rule_strength_level", "").strip())
        except ValueError:
            level = None
        # NaN fails both comparisons, so it is refused too.
        if level is None or not 0 <= level <= 1:
            problems.append("Conference strength: enter a level from 0 to 1.")
            strength, level = "", None

    close: int | None = None
    if raw.get("rule_close", "") == CLOSE_LOSS:
        margin = raw.get("rule_close_margin", "").strip()
        close, error = _whole(
            margin or str(DEFAULT_CLOSE_LOSS_MARGIN),
            "Close loss margin",
            MAX_CLOSE_LOSS_MARGIN,
        )
        problems.append(error)

    result = _choice(raw.get("rule_result", ""), ResultCondition.values)
    if result and kind in ("win", "loss"):
        problems.append("This kind of rule already sets the result.")
    if close is not None and (kind == "win" or result == ResultCondition.WIN):
        problems.append("A win cannot also be a close loss.")

    conditions = RuleConditions(
        result=result,
        winning_record=raw.get("rule_record", "") == RECORD_WINNING,
        group=group,
        conference=conference,
        level=_choice(raw.get("rule_level", ""), OpponentLevel.values),
        poll=poll,
        rank=rank,
        strength=strength,
        strength_level=level,
        venue=_choice(raw.get("rule_venue", ""), Venue.values),
        close_loss=close,
        conference_name=conferences.get(conference or 0, ""),
    )
    return tier, conditions, [p for p in problems if p]
