"""The three headline numbers at the top of a model's overview tab."""

from dataclasses import dataclass

from predictions.services.scorecard import Comparison, Scorecard

VEGAS_LABEL = "Vegas"


@dataclass(frozen=True, slots=True, kw_only=True)
class SummaryTiles:
    """Numbers already on the scorecard, picked out so they fit one screen.

    ``su_versus`` and ``close_versus`` compare the model with the Vegas favorite
    on the games it called, and are None when Vegas called none of them.
    """

    su_rate: float | None
    su_versus: Comparison | None
    close_rate: float | None
    close_versus: Comparison | None
    brier: float | None


def build_summary_tiles(card: Scorecard) -> SummaryTiles:
    """Return the headline numbers of ``card``; nothing new is computed."""
    su_vegas = next(
        (c for c in card.su_baselines if c.label == VEGAS_LABEL and c.n), None
    )
    return SummaryTiles(
        su_rate=card.su_rate,
        su_versus=su_vegas,
        close_rate=card.close_rate,
        close_versus=card.close_baseline if card.close_baseline.n else None,
        brier=next(
            (m.value for m in card.metrics if m.label.startswith("Brier")), None
        ),
    )
