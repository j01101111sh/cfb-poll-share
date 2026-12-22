"""The conditions a game-points rule may add, and what they read about a game.

Conditions are plain data so the engine, the config hash, a model's snapshot and
a recipe all share one form. Every fact about the opponent is the value as of
the game's kickoff (``rankings.services.opponent_facts``), so none of them can
see the game being scored or anything after it. A fact that is unknown fails
the condition that needs it.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from typing import Any

from rankings.models.points_rule import (
    Comparison,
    OpponentGroup,
    PointsRule,
    ResultCondition,
    Venue,
)
from stats.models import PollType


@dataclass(frozen=True, slots=True)
class Opponent:
    """What was known about the opponent when the game kicked off."""

    winning_record: bool = False
    power_4: bool = False
    group_of_5: bool = False
    conference_id: int | None = None
    level: str = ""
    # Rank in each poll that ranked the opponent, by poll type.
    ranks: Mapping[str, int] = field(default_factory=dict)
    conference_strength: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RuleConditions:
    """The extra things a rule requires; a default value requires nothing."""

    result: str = ""
    winning_record: bool = False
    group: str = ""
    conference: int | None = None
    level: str = ""
    poll: str = ""
    rank: int | None = None
    strength: str = ""
    strength_level: float | None = None
    venue: str = ""
    close_loss: int | None = None
    # Only for wording; two rules naming the same conference are the same rule.
    conference_name: str = field(default="", compare=False)

    def as_dict(self) -> dict[str, Any]:
        """Return only the conditions that are set, ready for JSON."""
        return {
            item.name: value
            for item in fields(self)
            if item.compare and (value := getattr(self, item.name)) != item.default
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RuleConditions:
        """Rebuild conditions saved with ``as_dict``."""
        names = {item.name for item in fields(cls) if item.compare}
        return cls(**{key: value for key, value in data.items() if key in names})

    @classmethod
    def from_rule(cls, rule: PointsRule) -> RuleConditions:
        """Read the conditions of a saved rule."""
        conference = rule.opponent_conference
        return cls(
            result=rule.result,
            winning_record=rule.opponent_winning_record,
            group=rule.opponent_group,
            conference=rule.opponent_conference_id,
            level=rule.opponent_level,
            poll=rule.opponent_poll,
            rank=rule.opponent_rank,
            strength=rule.opponent_strength,
            strength_level=rule.opponent_strength_level,
            venue=rule.venue,
            close_loss=rule.close_loss_margin,
            conference_name=conference.name if conference else "",
        )

    def holds(self, margin: int, venue: str, opponent: Opponent) -> bool:
        """Return whether every condition is true for one side of a game.

        ``margin`` is the team's score minus the opponent's.
        """
        return (
            self._result_holds(margin)
            and (not self.venue or self.venue == venue)
            and (not self.winning_record or opponent.winning_record)
            and self._group_holds(opponent)
            and (not self.level or opponent.level == self.level)
            and self._rank_holds(opponent)
            and self._strength_holds(opponent)
        )

    def _result_holds(self, margin: int) -> bool:
        """Check the result and close-loss conditions."""
        if self.result == ResultCondition.WIN and margin <= 0:
            return False
        if self.result == ResultCondition.LOSS and margin >= 0:
            return False
        return self.close_loss is None or -self.close_loss <= margin < 0

    def _group_holds(self, opponent: Opponent) -> bool:
        """Check the opponent's conference group."""
        match self.group:
            case OpponentGroup.POWER_4:
                return opponent.power_4
            case OpponentGroup.GROUP_OF_5:
                return opponent.group_of_5
            case OpponentGroup.CONFERENCE:
                return opponent.conference_id == self.conference
            case _:
                return True

    def _rank_holds(self, opponent: Opponent) -> bool:
        """Check the opponent's poll rank."""
        if not self.poll or self.rank is None:
            return True
        rank = opponent.ranks.get(self.poll)
        return rank is not None and rank <= self.rank

    def _strength_holds(self, opponent: Opponent) -> bool:
        """Check the opponent's conference strength."""
        if not self.strength or self.strength_level is None:
            return True
        value = opponent.conference_strength
        if value is None:
            return False
        if self.strength == Comparison.AT_LEAST:
            return value >= self.strength_level
        return value <= self.strength_level

    def phrases(self) -> list[str]:
        """Return each set condition in words."""
        words: list[str] = []
        if self.result:
            words.append(
                "in a win" if self.result == ResultCondition.WIN else "in a loss"
            )
        if self.close_loss is not None:
            words.append(f"lost by {self.close_loss} or fewer")
        if self.winning_record:
            words.append("opponent has a winning record")
        if self.group == OpponentGroup.CONFERENCE:
            words.append(
                f"opponent in the {self.conference_name or 'named conference'}"
            )
        elif self.group:
            words.append(f"opponent in the {OpponentGroup(self.group).label}")
        if self.level:
            words.append(f"opponent is {self.level.upper()}")
        if self.poll:
            words.append(f"opponent in the {PollType(self.poll).label} top {self.rank}")
        if self.strength:
            word = "at least" if self.strength == Comparison.AT_LEAST else "at most"
            words.append(
                f"opponent's conference strength {word} {self.strength_level:g}"
            )
        if self.venue:
            words.append(Venue(self.venue).label.lower())
        return words
