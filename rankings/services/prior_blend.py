"""Blend the previous season's stats into a ranking (docs/prior-season-blend.md).

The blend happens on the stored inputs, before any derived stat is computed and
before normalization. A team's blended input is ``current + w * prior`` for a
total (yards, games, points), where ``w`` is the prior weight for that team. A
derived ratio such as yards per game is then worked out from the blended
totals, so it is a games-weighted mix of the two seasons, never an average of
two ratios. A stat that is not a total (strength of schedule, strength of
record, conference strength) is mixed as ``(current + w * prior) / (1 + w)``.

The functions here are pure: the queries that load the current and prior
inputs live in ``compute`` and ``as_of``.
"""

import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal

from rankings.models.ranking_config import PriorMode, RankingConfig
from stats.services.conference_strength import CONFERENCE_STRENGTH_KEY
from stats.services.game_totals import OPP_WIN_PCT_KEY
from stats.services.opponent_adjusted import ADJUSTED_KEYS
from stats.services.strength_of_record import SOR_KEY

logger = logging.getLogger(__name__)

# Inputs that are not totals: they are mixed by weighted mean, not summed.
MEAN_KEYS = frozenset(
    {OPP_WIN_PCT_KEY, SOR_KEY, CONFERENCE_STRENGTH_KEY, *ADJUSTED_KEYS}
)

type Inputs = dict[int, dict[str, float]]


@dataclass(frozen=True, slots=True)
class PriorSetting:
    """The prior-season option of a ranking, as plain values.

    ``weight`` is the weight of one prior game next to one current game (the
    starting weight when decaying). ``decay_games`` is the games a team must
    play before a decaying weight reaches zero.
    """

    mode: str = PriorMode.OFF
    weight: float = 0.0
    decay_games: int = 1

    @property
    def enabled(self) -> bool:
        """Return whether any prior season is blended in."""
        return self.mode != PriorMode.OFF

    @classmethod
    def from_config(cls, config: RankingConfig) -> PriorSetting:
        """Read the setting from a (possibly unsaved) ranking."""
        weight = (
            1.0 if config.prior_mode == PriorMode.FULL else float(config.prior_weight)
        )
        return cls(str(config.prior_mode), weight, int(config.prior_decay_games))

    @classmethod
    def from_snapshot(cls, snapshot: Mapping[str, object] | None) -> PriorSetting:
        """Read the setting from a predictive model's frozen ``prior`` entry."""
        if snapshot is None:
            return cls()
        return cls(
            str(snapshot["mode"]),
            float(str(snapshot["weight"])),
            int(str(snapshot["decay_games"])),
        )


def canonical_prior(config: RankingConfig) -> dict[str, object] | None:
    """Return the setting in one canonical, JSON-ready form, or None when off.

    Used by the config hash and the model snapshot. Values the mode ignores are
    dropped, so two recipes that score the same hash the same.
    """
    if not config.has_prior:
        return None
    weight = Decimal(1) if config.prior_mode == PriorMode.FULL else config.prior_weight
    return {
        "mode": str(config.prior_mode),
        "weight": format(Decimal(weight).normalize(), "f"),
        "decay_games": (
            int(config.prior_decay_games)
            if config.prior_mode == PriorMode.DECAYING
            else 0
        ),
    }


def prior_weight(setting: PriorSetting, games_played: float) -> float:
    """Return the weight of the prior season for a team with ``games_played`` games."""
    match setting.mode:
        case PriorMode.FULL | PriorMode.FIXED:
            return setting.weight
        case PriorMode.DECAYING:
            fade = max(0.0, 1.0 - games_played / setting.decay_games)
            return setting.weight * fade
        case _:
            return 0.0


def weight_curve(setting: PriorSetting, max_games: int = 12) -> list[tuple[int, float]]:
    """Return ``(games played, prior weight)`` for 0 to ``max_games`` games."""
    return [(n, prior_weight(setting, n)) for n in range(max_games + 1)]


def blend_team(
    current: Mapping[str, float] | None,
    prior: Mapping[str, float] | None,
    weight: float,
    keys: Collection[str],
) -> dict[str, float]:
    """Return one team's blended inputs for ``keys``.

    With no weight the current values are returned as they are. With a weight,
    a key the team has no prior value for is left out, so the scoring engine
    applies the ranking's missing-value policy to it. A key with no current
    value takes the weighted prior alone.
    """
    cur = current or {}
    if weight <= 0:
        return {key: cur[key] for key in keys if key in cur}
    pri = prior or {}
    blended: dict[str, float] = {}
    for key in keys:
        if key not in pri:
            continue
        if key in MEAN_KEYS:
            if key in cur:
                blended[key] = (cur[key] + weight * pri[key]) / (1 + weight)
            else:
                blended[key] = pri[key]
        else:
            blended[key] = cur.get(key, 0.0) + weight * pri[key]
    return blended


def blend_inputs(
    current: Mapping[int, dict[str, float]],
    prior: Mapping[int, dict[str, float]],
    setting: PriorSetting,
    games: Mapping[int, float],
    keys: Collection[str],
) -> Inputs:
    """Blend every team's stored inputs; return ``{team id: {key: value}}``.

    ``games`` is each team's games played in the current season (used by the
    decaying mode only; a team missing from it has played none). A team with
    neither current nor prior values is left out.
    """
    blended: Inputs = {}
    for team_id in current.keys() | prior.keys():
        weight = prior_weight(setting, games.get(team_id, 0.0))
        values = blend_team(current.get(team_id), prior.get(team_id), weight, keys)
        if values:
            blended[team_id] = values
    return blended


def curve_for(config: RankingConfig) -> tuple[tuple[int, float], ...]:
    """Return the weight curve the builder shows for ``config``.

    Empty when the prior season is off. A constant weight gives two points
    (no games and a full season); a fading weight gives one per game up to the
    game where it reaches zero.
    """
    setting = PriorSetting.from_config(config)
    if not setting.enabled:
        return ()
    if setting.mode == PriorMode.DECAYING:
        return tuple(weight_curve(setting, setting.decay_games))
    return tuple(weight_curve(setting, 12)[::12])
