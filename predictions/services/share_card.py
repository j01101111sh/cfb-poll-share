"""A model's scorecard and a bracket as shareable image cards (#496).

Both cards are built from what the pages already show, so a picture never
says more than the page does. Access is the caller's job. Footers name the
site only: a link-only model or bracket never has its address drawn into an
image, and an instance-public one is found from the site's lists.
"""

from collections.abc import Sequence

from django.conf import settings

from core.services.share_card import CardRow, ShareCard
from predictions.models import Bracket, BracketPick, PredictiveModel
from predictions.services.bracket_formats import BracketFormat, parse_format
from predictions.services.bracket_grading import BracketGrade, SlotStatus, grade_bracket
from predictions.services.bracket_page import field_standing
from predictions.services.bracket_view import (
    GameCard,
    RoundColumn,
    picked_columns,
    school_names,
)
from predictions.services.scorecard import Comparison, Scorecard

# Words for a graded pick; colour is never the only signal.
_STATUS_WORDS = {
    SlotStatus.CORRECT: ("Correct", "good"),
    SlotStatus.WRONG: ("Wrong", "bad"),
    SlotStatus.PENDING: ("Pending", ""),
    SlotStatus.NO_CALL: ("No call", ""),
}


def _percent(rate: float | None) -> str:
    """Return a whole-number percentage, or a dash when there is no rate."""
    return "—" if rate is None else f"{rate:.0%}"


def _versus(comparison: Comparison) -> CardRow | None:
    """Return the model-versus-baseline row, or None when nothing was compared."""
    if not comparison.n or comparison.difference is None:
        return None
    gap = comparison.difference * 100
    tone = "good" if gap > 0 else "bad" if gap < 0 else ""
    return CardRow(
        marker="vs",
        label=f"{comparison.label} ({comparison.n} games)",
        value=f"{_percent(comparison.model_rate)} to {_percent(comparison.baseline_rate)}",
        tone=tone,
    )


def scorecard_card(model: PredictiveModel, card: Scorecard) -> ShareCard:
    """Return the card for ``model``'s scorecard at the chosen season."""
    rows = [
        CardRow(
            marker="SU",
            label="Straight-up picks",
            value=f"{card.su_correct}-{card.graded - card.su_correct} "
            f"({_percent(card.su_rate)})",
        )
    ]
    rows.extend(
        row
        for comparison in (*card.su_baselines, *card.close_baselines)
        if (row := _versus(comparison)) is not None
    )
    if card.close_graded:
        rows.append(
            CardRow(
                marker="±7",
                label="Close games",
                value=f"{card.close_su_correct}-{card.close_graded - card.close_su_correct} "
                f"({_percent(card.close_rate)})",
            )
        )
    rows.extend(
        CardRow(marker="", label=metric.label, value=f"{metric.value:.3f}")
        for metric in card.metrics
        if metric.value is not None
    )
    season = card.season or "All seasons"
    return ShareCard(
        title=model.name,
        subtitle=f"Locked picks, graded · {season} · {card.graded} games",
        rows=tuple(rows),
        footer=f"{settings.SITE_NAME} · picks locked before kickoff",
        name=f"model-{model.slug}-scorecard",
    )


def _pick_row(marker: str, game: GameCard) -> CardRow:
    """Return one picked game as a row: the winner over the other side."""
    picked, other = (
        (game.home, game.away) if game.home.winner else (game.away, game.home)
    )
    seed = "" if picked.seed is None else f"({picked.seed}) "
    words, tone = ("", "") if game.status is None else _STATUS_WORDS[game.status]
    return CardRow(
        marker=marker,
        label=f"{seed}{picked.name} over {other.name}",
        value=words,
        tone=tone,
    )


def bracket_card(
    bracket: Bracket,
    fmt: BracketFormat,
    columns: Sequence[RoundColumn],
    grade: BracketGrade,
) -> ShareCard:
    """Return the card for a bracket: the champion line, then each pick."""
    rows: list[CardRow] = []
    for column in columns:
        marker = "Final" if column is columns[-1] else f"R{column.number}"
        rows.extend(_pick_row(marker, game) for game in column.cards)
    final = columns[-1].cards[0] if columns and columns[-1].cards else None
    champion = ""
    if final is not None:
        winner = final.home if final.home.winner else final.away
        champion = f"Champion: {winner.name}"
    return ShareCard(
        title=bracket.name,
        subtitle=" · ".join(
            part
            for part in (
                champion,
                f"{grade.earned} of {grade.total_possible} points",
            )
            if part
        ),
        rows=tuple(rows),
        footer=f"{settings.SITE_NAME} · {fmt.name} bracket, locked before the first kickoff",
        name=f"bracket-{bracket.slug}",
    )


def bracket_card_for(bracket: Bracket) -> ShareCard:
    """Build the bracket's card from scratch, for the image endpoint.

    The bracket page already holds these pieces and calls ``bracket_card``
    directly; this repeats its reads so the picture can be fetched alone.
    """
    fmt = parse_format(bracket.format_snapshot, "bracket")
    picks = list(BracketPick.objects.filter(bracket=bracket))
    seeds = {int(seed): team for seed, team in bracket.seeds.items()}
    standing = field_standing(bracket.field, fmt, seeds)
    grade = grade_bracket(bracket, fmt, standing.real, picks)
    names = school_names(
        {
            team
            for pick in picks
            for team in (pick.home_team_season_id, pick.away_team_season_id)
        }
    )
    return bracket_card(
        bracket, fmt, picked_columns(bracket, fmt, picks, grade, names), grade
    )
