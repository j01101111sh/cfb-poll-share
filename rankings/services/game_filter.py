"""Limit which games feed a ranking's stats (docs/game-filters.md).

Two options, both read from box scores, so they work in the as-of path only:

- ``fbs_only``: count only games whose **opponent** was an FBS team that season.
- ``last_n``: count only each team's most recent N games, newest first by
  kickoff. With ``reach_back`` a team with fewer than N qualifying games this
  season also takes its latest qualifying games from last season.

The window is applied after the FBS filter, so "last 6 games, FBS only" means
the last six games against FBS opponents. Everything here is a plain function
of a setting and rows already read, so the loader in ``as_of`` stays small and
the rules can be tested without a database.
"""

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db.models import F, Q

from rankings.models.ranking_config import RankingConfig
from stats.models import Classification

logger = logging.getLogger(__name__)

type GameRef = tuple[datetime, int]


@dataclass(frozen=True, slots=True)
class GameFilter:
    """The game filters of a ranking, as plain values.

    ``last_n`` is None for "every game". ``reach_back`` only matters with a
    ``last_n``.
    """

    fbs_only: bool = False
    last_n: int | None = None
    reach_back: bool = False

    @property
    def active(self) -> bool:
        """Return whether any filter is on."""
        return self.fbs_only or self.last_n is not None

    @classmethod
    def from_config(cls, config: RankingConfig) -> GameFilter:
        """Read the setting from a (possibly unsaved) ranking."""
        last_n = config.last_n_games
        return cls(
            fbs_only=bool(config.fbs_opponents_only),
            last_n=int(last_n) if last_n is not None else None,
            reach_back=bool(config.last_n_reach_back) and last_n is not None,
        )

    @classmethod
    def from_snapshot(cls, snapshot: Mapping[str, Any] | None) -> GameFilter:
        """Read the setting from a predictive model's frozen ``game_filter`` entry."""
        if snapshot is None:
            return cls()
        last_n = snapshot.get("last_n")
        return cls(
            fbs_only=bool(snapshot.get("fbs_only", False)),
            last_n=int(last_n) if last_n is not None else None,
            reach_back=bool(snapshot.get("reach_back", False)),
        )

    def canonical(self) -> dict[str, Any] | None:
        """Return the setting in one canonical, JSON-ready form, or None when off.

        Used by the config hash and the model snapshot. ``reach_back`` is kept
        only with a ``last_n``, so recipes that score the same hash the same.
        """
        if not self.active:
            return None
        payload: dict[str, Any] = {"fbs_only": self.fbs_only, "last_n": self.last_n}
        if self.last_n is not None:
            payload["reach_back"] = self.reach_back
        return payload

    def describe(self) -> str:
        """Return one sentence on what the filters do, or "" when none is on."""
        parts: list[str] = []
        if self.fbs_only:
            parts.append("only games against FBS opponents count")
        if self.last_n is not None:
            window = (
                f"each team's last {self.last_n} game{'s' if self.last_n != 1 else ''}"
            )
            if self.reach_back:
                window += (
                    " (a team with fewer this season also uses its latest games "
                    "from last season)"
                )
            parts.append(f"only {window} count")
        if not parts:
            return ""
        return "Game filters: " + "; ".join(parts) + "."

    def config_fields(self) -> dict[str, Any]:
        """Return the ``RankingConfig`` fields that carry this setting."""
        return {
            "fbs_opponents_only": self.fbs_only,
            "last_n_games": self.last_n,
            "last_n_reach_back": self.reach_back,
        }


def fbs_opponent_q(prefix: str = "") -> Q:
    """Return the ``TeamGameStat`` filter for games against an FBS opponent.

    The opponent is the other side of the game, and its division is the one it
    had in that game's season (a team that moved up is FCS before the move).
    ``prefix`` is the path to the ``TeamGameStat`` row.
    """
    team = f"{prefix}team_season"
    game = f"{prefix}game"
    fbs = Classification.FBS
    return Q(
        **{team: F(f"{game}__home_team_season")},
        **{f"{game}__away_team_season__classification": fbs},
    ) | Q(
        **{team: F(f"{game}__away_team_season")},
        **{f"{game}__home_team_season__classification": fbs},
    )


def newest_first(games: Iterable[GameRef]) -> list[GameRef]:
    """Return ``games`` newest kickoff first; ties go to the higher game id."""
    return sorted(set(games), reverse=True)


def select_window(
    current: Mapping[int, Iterable[GameRef]],
    prior: Mapping[int, Iterable[GameRef]],
    last_n: int,
    reach_back: bool,
) -> dict[int, list[int]]:
    """Return ``{team id: game ids in its window}``, newest first.

    ``current`` and ``prior`` map a team to its qualifying ``(kickoff, game id)``
    pairs this season and last. The window holds the team's newest ``last_n``
    current games. With ``reach_back`` and fewer than ``last_n`` current games,
    the newest prior games fill the rest; they are always older than every
    current game. A team with no games in the window is absent.
    """
    chosen: dict[int, list[int]] = {}
    for team_id in set(current) | (set(prior) if reach_back else set()):
        games = [g for _kickoff, g in newest_first(current.get(team_id, ()))][:last_n]
        if reach_back and len(games) < last_n:
            older = [g for _kickoff, g in newest_first(prior.get(team_id, ()))]
            games += older[: last_n - len(games)]
        if games:
            chosen[team_id] = games
    return chosen
