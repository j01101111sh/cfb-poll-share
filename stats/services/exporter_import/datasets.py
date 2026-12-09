"""The exporter datasets this importer understands, and how to spot them.

A file is recognised by its header row, never by its name. Headers are compared
after dropping case, spaces, underscores and dashes, so ``Game Id``,
``GameId`` and ``game_id`` are the same column.
"""

import re
from dataclasses import dataclass
from enum import StrEnum, auto
from typing import Final


class Dataset(StrEnum):
    """One exporter dataset, named after the API endpoint behind it."""

    CONFERENCES = auto()
    TEAMS = auto()
    GAMES = auto()
    GAMES_TEAMS = auto()
    GAMES_PLAYERS = auto()
    STATS_SEASON = auto()
    STATS_ADVANCED = auto()
    PLAYER_SEASON = auto()
    ROSTER = auto()
    RANKINGS = auto()
    LINES = auto()
    RATINGS_SP = auto()
    RATINGS_SRS = auto()
    RATINGS_ELO = auto()
    RATINGS_FPI = auto()


def normalize(header: str) -> str:
    """Return ``header`` lower-cased with spaces, underscores and dashes removed."""
    return re.sub(r"[\s_\-]+", "", header.strip().lstrip("﻿")).lower()


@dataclass(frozen=True, slots=True)
class Spec:
    """How to recognise a dataset and what it needs to be usable."""

    dataset: Dataset
    # Columns that identify the dataset; all must be present to claim the file.
    signature: frozenset[str]
    # Columns the converter reads; a file claimed by its signature that lacks
    # any of these is reported with the missing names.
    required: frozenset[str]
    # Display names, for messages.
    label: str


def _spec(
    dataset: Dataset, label: str, signature: list[str], required: list[str]
) -> Spec:
    """Build a ``Spec`` from readable header names."""
    return Spec(
        dataset,
        frozenset(normalize(name) for name in signature),
        frozenset(normalize(name) for name in [*signature, *required]),
        label,
    )


# Ordered most specific first: the first spec whose signature fits wins.
SPECS: Final = (
    _spec(
        Dataset.GAMES_PLAYERS,
        "Games > Players (/games/players)",
        ["Game Id", "Stat Type", "Athlete"],
        ["Team", "HomeAway", "Stat Category", "Stat"],
    ),
    _spec(
        Dataset.GAMES_TEAMS,
        "Games > Teams (/games/teams)",
        ["Game Id", "Stat Category", "Stat"],
        ["Team", "HomeAway"],
    ),
    _spec(
        Dataset.GAMES,
        "Games (/games)",
        ["HomeTeam", "AwayTeam", "HomeId", "AwayId"],
        ["Id", "Season", "Week", "SeasonType"],
    ),
    _spec(
        Dataset.LINES,
        "Betting (/lines)",
        ["LineProvider", "FormattedSpread", "HomeTeam"],
        ["Id", "AwayTeam", "Spread"],
    ),
    _spec(
        Dataset.TEAMS,
        "Teams (/teams)",
        ["School", "Mascot", "Location Name"],
        ["Id", "Classification", "Conference"],
    ),
    _spec(
        Dataset.CONFERENCES,
        "Conferences (/conferences)",
        ["ShortName", "MemberCount"],
        ["Id", "Name"],
    ),
    _spec(
        Dataset.STATS_ADVANCED,
        "Stats > Season > Advanced (/stats/season/advanced)",
        ["Offense Plays", "Defense Plays"],
        ["Season", "Team"],
    ),
    _spec(
        Dataset.STATS_SEASON,
        "Stats > Season (/stats/season)",
        ["StatName", "StatValue"],
        ["Season", "Team"],
    ),
    _spec(
        Dataset.PLAYER_SEASON,
        "Stats > Player > Season (/stats/player/season)",
        ["PlayerId", "StatType", "Category"],
        ["Season", "Player", "Team", "Stat"],
    ),
    _spec(
        Dataset.ROSTER,
        "Roster (/roster)",
        ["FirstName", "LastName", "Jersey"],
        ["Id", "Team", "Year", "Position"],
    ),
    _spec(
        Dataset.RANKINGS,
        "Rankings (/rankings)",
        ["Poll", "Rank", "School"],
        ["Season", "SeasonType", "Week"],
    ),
    _spec(
        Dataset.RATINGS_SP,
        "Ratings > SP+ (/ratings/sp)",
        ["SecondOrderWins", "Offense Rating"],
        ["Year", "Team", "Rating"],
    ),
    _spec(
        Dataset.RATINGS_FPI,
        "Ratings > FPI (/ratings/fpi)",
        ["Fpi", "ResumeRanks Fpi"],
        ["Year", "Team"],
    ),
    _spec(
        Dataset.RATINGS_ELO,
        "Ratings > Elo (/ratings/elo)",
        ["Elo"],
        ["Year", "Team"],
    ),
    _spec(
        Dataset.RATINGS_SRS,
        "Ratings > SRS (/ratings/srs)",
        ["Division", "Ranking", "Rating"],
        ["Year", "Team"],
    ),
)

SPEC_BY_DATASET: Final = {spec.dataset: spec for spec in SPECS}


def detect(headers: list[str]) -> Spec | None:
    """Return the spec whose signature fits ``headers``, or None."""
    present = {normalize(header) for header in headers}
    for spec in SPECS:
        if spec.signature <= present:
            return spec
    return None


def missing_columns(spec: Spec, headers: list[str]) -> list[str]:
    """Return the required columns of ``spec`` that ``headers`` lack, sorted."""
    present = {normalize(header) for header in headers}
    return sorted(spec.required - present)
