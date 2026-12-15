"""The registry of resource syncs and the order they run in.

Each resource (teams, games, stats, ...) registers a callable and names the
resources it depends on. The orchestrator asks the registry for an order in
which every resource comes after its dependencies.
"""

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter

from core.services import features
from stats.models import SyncRun
from stats.services.cfbd_client import ResponseSource
from stats.services.sync_units import UnitProgress

logger = logging.getLogger(__name__)

TEAMS = "teams"
PLAYERS = "players"
GAMES = "games"
STATS = "stats"
POLLS = "polls"
RATINGS = "ratings"
LINES = "lines"

# The feature that gates player data (#730); see core/services/features.py.
PLAYER_STATS_FEATURE = "player_stats"


@dataclass(frozen=True, slots=True)
class SyncContext:
    """What a resource sync is told about the run it belongs to."""

    run: SyncRun
    # The live client, or the archive when re-deriving.
    client: ResponseSource
    season: int
    # None means the whole season.
    week: int | None

    @property
    def units(self) -> UnitProgress:
        """Progress of the units inside each resource, kept on the run."""
        return UnitProgress(self.run)


@dataclass(frozen=True, slots=True)
class SyncResult:
    """What a resource sync reports back."""

    rows_upserted: int = 0
    # Weeks whose stored data changed.
    weeks: frozenset[int] = field(default_factory=frozenset)


type ResourceSync = Callable[[SyncContext], SyncResult]


@dataclass(frozen=True, slots=True)
class ResourceSpec:
    """A registered resource sync."""

    name: str
    sync: ResourceSync
    depends_on: tuple[str, ...]
    # Essential resources (game status, for locking and grading) still run when
    # the budget guard has paused everything else.
    essential: bool = False
    # CFBD calls one full-season run of this resource makes, for the first-sync
    # estimate. Keep it in step with the "CFBD calls" section of the resource's doc.
    season_calls: int = 1
    # CFBD calls a run narrowed to one regular-season week makes, for the
    # weekly schedule's projection.
    week_calls: int = 1
    # Prices a run when the cost depends on stored data or settings, so a fixed
    # count would be wrong. Takes ``(season, week)`` and returns the calls it
    # would make; ``season_calls`` is then only the fallback for the first-sync
    # and schedule estimates.
    estimate: Callable[[int, int | None], int] | None = None
    # The part of ``season_calls`` and ``week_calls`` that only player stats
    # need. It drops out of every estimate while FEATURE_PLAYER_STATS is off.
    player_season_calls: int = 0
    player_week_calls: int = 0

    def effective_season_calls(self) -> int:
        """Return ``season_calls`` less the player-only calls while they are off."""
        if features.is_enabled(PLAYER_STATS_FEATURE):
            return self.season_calls
        return self.season_calls - self.player_season_calls

    def effective_week_calls(self) -> int:
        """Return ``week_calls`` less the player-only calls while they are off."""
        if features.is_enabled(PLAYER_STATS_FEATURE):
            return self.week_calls
        return self.week_calls - self.player_week_calls


class SyncRegistry:
    """Holds resource syncs and orders them by dependency."""

    def __init__(self) -> None:
        """Create an empty registry."""
        self._specs: dict[str, ResourceSpec] = {}

    def register(
        self,
        name: str,
        sync: ResourceSync,
        *,
        depends_on: Iterable[str] = (),
        essential: bool = False,
        season_calls: int = 1,
        week_calls: int = 1,
        estimate: Callable[[int, int | None], int] | None = None,
        player_season_calls: int = 0,
        player_week_calls: int = 0,
    ) -> None:
        """Register ``sync`` under ``name``, replacing any earlier one.

        ``essential`` keeps the resource running when the budget guard pauses
        the rest; use it only for game-status syncs. ``season_calls`` is the
        number of CFBD calls a full-season run makes, used for call estimates;
        ``week_calls`` is the same for a run narrowed to one week. ``estimate``
        replaces them for a run of a known season (and week) when the real cost
        depends on data or settings; see ``calls_for``. ``player_season_calls``
        and ``player_week_calls`` are the share of those counts that only player
        stats need, left out of estimates while that feature is off.
        """
        self._specs[name] = ResourceSpec(
            name,
            sync,
            tuple(depends_on),
            essential,
            season_calls,
            week_calls,
            estimate,
            player_season_calls,
            player_week_calls,
        )

    def has(self, name: str) -> bool:
        """Return whether ``name`` is registered."""
        return name in self._specs

    def unregister(self, name: str) -> None:
        """Remove a resource; unknown names are ignored."""
        self._specs.pop(name, None)

    def names(self) -> list[str]:
        """Return every registered resource name in dependency order."""
        return self.ordered(None)

    def ordered(self, only: Sequence[str] | None) -> list[str]:
        """Return the resources to run, dependencies first.

        Args:
            only: Resource names to run, or None for all. Dependencies are not
                added automatically: ``only=["stats"]`` runs just stats.

        Raises:
            KeyError: If a name (or a dependency of a registered resource) is
                not registered.
            ValueError: If the dependencies form a cycle.
        """
        graph = {name: set(spec.depends_on) for name, spec in self._specs.items()}
        for name, deps in graph.items():
            for dep in deps:
                if dep not in self._specs:
                    raise KeyError(f"{name} depends on unregistered resource {dep}")
        try:
            order = list(TopologicalSorter(graph).static_order())
        except CycleError as error:
            raise ValueError(f"Sync resources form a cycle: {error.args[1]}") from error
        if only is None:
            return order
        unknown = [name for name in only if name not in self._specs]
        if unknown:
            raise KeyError(f"Unregistered sync resources: {', '.join(unknown)}")
        return [name for name in order if name in only]

    def season_calls(self) -> int:
        """Return the CFBD calls one full-season run of every resource makes."""
        return sum(spec.effective_season_calls() for spec in self._specs.values())

    def calls_for(self, name: str, season: int, week: int | None = None) -> int:
        """Return the calls ``name`` makes for ``season`` (and ``week``).

        Uses the resource's own ``estimate`` when it has one, else its fixed
        ``season_calls``.
        """
        spec = self._specs[name]
        if spec.estimate is not None:
            return spec.estimate(season, week)
        return spec.effective_season_calls()

    def get(self, name: str) -> ResourceSpec:
        """Return the spec for ``name``."""
        return self._specs[name]


# The registry the app's own resource syncs (E5-04 onward) register with.
registry = SyncRegistry()
