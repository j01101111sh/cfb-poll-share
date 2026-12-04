"""Sync betting lines from CFBD's ``/lines``.

One call per season type: a full-season run asks for the regular season and the
postseason (2 calls), a run narrowed to a week asks for that week of the
regular season (1 call).

``BettingLine`` is append-only (ADR 0005). Each fetch is compared with the
provider's latest stored row for the game, and a new row, stamped with the
fetch time, is written only when a number changed. Lines for games we have not
stored are skipped and logged; the games sync runs first.

The spread is stored from the home team's perspective, negative meaning the
home team is favored. CFBD's ``formattedSpread`` ("Georgia -7.5") names the
favorite, so every spread is checked against it. A row that disagrees is not
stored, and the run fails after the good rows are saved: a flipped sign
silently grades every pick backwards, so it must be loud.
"""

import logging
import re
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from stats.models import BettingLine, Game, SeasonType
from stats.services.cfbd_client import JSONValue
from stats.services.sync_games import _int
from stats.services.sync_registry import (
    GAMES,
    LINES,
    SyncContext,
    SyncResult,
    registry,
)
from stats.services.sync_teams import _records

logger = logging.getLogger(__name__)

LINES_ENDPOINT = "/lines"

# "Georgia -7.5", "Ohio State +3": a team name then a signed number.
_FORMATTED = re.compile(r"^(?P<team>.+?)\s+(?P<number>[+-]?\d+(?:\.\d+)?)$")
# CFBD writes a pick'em as one of these words, with or without a team.
_PICK_WORDS = frozenset({"even", "pick", "pickem", "pick'em", "pk", "ev"})

_COMPARED = (
    "spread",
    "spread_open",
    "total",
    "total_open",
    "home_moneyline",
    "away_moneyline",
)


class LineSignMismatchError(Exception):
    """One or more spreads disagreed with their ``formattedSpread``."""


@dataclass(frozen=True, slots=True)
class LineRecord:
    """One provider's line on one game, already parsed."""

    game_cfbd_id: int
    provider: str
    spread: Decimal | None
    spread_open: Decimal | None
    total: Decimal | None
    total_open: Decimal | None
    home_moneyline: int | None
    away_moneyline: int | None
    formatted_spread: str | None
    home_team: str
    away_team: str


def _decimal(value: JSONValue) -> Decimal | None:
    """Return ``value`` as a Decimal if it is a finite number, else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = Decimal(str(value))
    return number if number.is_finite() else None


def spread_matches(
    spread: Decimal, formatted: str, home_team: str, away_team: str
) -> bool:
    """Return whether ``spread`` (home perspective) agrees with ``formatted``.

    "Home -7.5" means the home team gives 7.5, so the spread is -7.5.
    "Away -7.5" means the away team gives 7.5, so the spread is +7.5. A pick'em
    word means a spread of 0. A team name that is neither side, or a string
    that cannot be read, is not a match.
    """
    text = formatted.strip()
    if text.lower() in _PICK_WORDS:
        return spread == 0
    found = _FORMATTED.match(text)
    if found is None:
        return False
    team, number = found["team"].strip().lower(), Decimal(found["number"])
    if number == 0:
        return spread == 0
    if team == home_team.lower():
        return spread == number
    if team == away_team.lower():
        return spread == -number
    return False


def parse_lines(payload: JSONValue) -> list[LineRecord]:
    """Build one record per game and provider from a ``/lines`` body.

    Rows without a game id, and provider entries without a name, are skipped
    and logged. A repeated provider on one game keeps its last entry.
    """
    records: dict[tuple[int, str], LineRecord] = {}
    for game in _records(payload, LINES_ENDPOINT):
        game_id = _int(game.get("id"))
        home, away = game.get("homeTeam"), game.get("awayTeam")
        entries = game.get("lines")
        if (
            game_id is None
            or not isinstance(home, str)
            or not isinstance(away, str)
            or not isinstance(entries, list)
        ):
            logger.warning("Skipping /lines row %r without id, teams or lines", game_id)
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            provider = entry.get("provider")
            if not isinstance(provider, str) or not provider.strip():
                logger.warning("Skipping a line on game %d without a provider", game_id)
                continue
            formatted = entry.get("formattedSpread")
            records[(game_id, provider.strip())] = LineRecord(
                game_cfbd_id=game_id,
                provider=provider.strip(),
                spread=_decimal(entry.get("spread")),
                spread_open=_decimal(entry.get("spreadOpen")),
                total=_decimal(entry.get("overUnder")),
                total_open=_decimal(entry.get("overUnderOpen")),
                home_moneyline=_int(entry.get("homeMoneyline")),
                away_moneyline=_int(entry.get("awayMoneyline")),
                formatted_spread=formatted if isinstance(formatted, str) else None,
                home_team=home,
                away_team=away,
            )
    return list(records.values())


def _store(context: SyncContext, records: list[LineRecord]) -> tuple[SyncResult, int]:
    """Append the changed lines; return the result and how many rows were rejected."""
    fetched_at = timezone.now()
    rejected = 0
    written = 0
    weeks: set[int] = set()
    with transaction.atomic():
        games = {
            g.cfbd_id: g
            for g in Game.objects.filter(
                cfbd_id__in={r.game_cfbd_id for r in records}, season_id=context.season
            )
        }
        # Latest stored row per (game, provider); rows are ordered by fetch time.
        latest: dict[tuple[int, str], BettingLine] = {}
        for row in BettingLine.objects.filter(game__in=games.values()).order_by(
            "fetched_at"
        ):
            latest[(row.game_id, row.provider)] = row

        new_rows: list[BettingLine] = []
        unknown: set[int] = set()
        for record in records:
            game = games.get(record.game_cfbd_id)
            if game is None:
                unknown.add(record.game_cfbd_id)
                continue
            if record.spread is not None:
                if record.formatted_spread is None:
                    logger.warning(
                        "Line on game %d from %s has a spread but no formattedSpread;"
                        " the sign is unchecked",
                        record.game_cfbd_id,
                        record.provider,
                    )
                elif not spread_matches(
                    record.spread,
                    record.formatted_spread,
                    record.home_team,
                    record.away_team,
                ):
                    rejected += 1
                    logger.error(
                        "Line on game %d from %s: spread %s disagrees with %r",
                        record.game_cfbd_id,
                        record.provider,
                        record.spread,
                        record.formatted_spread,
                    )
                    continue
            line = BettingLine(
                game=game,
                provider=record.provider,
                fetched_at=fetched_at,
                spread=record.spread,
                spread_open=record.spread_open,
                total=record.total,
                total_open=record.total_open,
                home_moneyline=record.home_moneyline,
                away_moneyline=record.away_moneyline,
                sync_run=context.run,
            )
            previous = latest.get((game.pk, record.provider))
            if previous is not None and all(
                getattr(previous, name) == getattr(line, name) for name in _COMPARED
            ):
                continue
            new_rows.append(line)
            weeks.add(game.week)
        BettingLine.objects.bulk_create(new_rows)
        written = len(new_rows)
        if unknown:
            logger.warning(
                "Skipped lines for %d games that are not stored: %s",
                len(unknown),
                sorted(unknown),
            )
    return SyncResult(rows_upserted=written, weeks=frozenset(weeks)), rejected


def sync_lines(context: SyncContext) -> SyncResult:
    """Sync betting lines for ``context.season`` (and week, if narrowed).

    Costs 2 CFBD calls for a whole season (regular season and postseason) and
    1 for a single week of the regular season.

    Raises:
        LineSignMismatchError: After storing the valid lines, if any spread
            disagreed with its ``formattedSpread``.
    """
    if context.week is None:
        feeds = [(SeasonType.REGULAR, {}), (SeasonType.POSTSEASON, {})]
    else:
        feeds = [(SeasonType.REGULAR, {"week": context.week})]

    rows, rejected = 0, 0
    weeks: set[int] = set()
    for season_type, extra in feeds:
        payload = context.client.get(
            LINES_ENDPOINT,
            {"year": context.season, "seasonType": season_type.value, **extra},
        )
        result, bad = _store(context, parse_lines(payload))
        rows += result.rows_upserted
        weeks |= result.weeks
        rejected += bad
    if rejected:
        raise LineSignMismatchError(
            f"{rejected} betting lines had a spread that disagrees with"
            " formattedSpread; they were not stored. See the error log."
        )
    return SyncResult(rows_upserted=rows, weeks=frozenset(weeks))


registry.register(LINES, sync_lines, depends_on=[GAMES], season_calls=2)
