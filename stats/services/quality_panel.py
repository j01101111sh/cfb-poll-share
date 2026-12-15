"""The latest data quality findings, shaped for the operations dashboard."""

from dataclasses import dataclass

from stats.models import DataQualityFinding, SyncRun

# Findings listed on the panel; the summary counts all of them.
PANEL_ROW_LIMIT = 15


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityPanel:
    """What the latest checked run found."""

    run: SyncRun | None
    # (check label, finding count, check key); -1 means the check itself failed.
    counts: list[tuple[str, int, str]]
    findings: list[DataQualityFinding]
    total: int

    @property
    def clean(self) -> bool:
        """Return whether a run was checked and nothing was flagged."""
        return self.run is not None and self.total == 0 and not self.failed

    @property
    def failed(self) -> bool:
        """Return whether any check could not run."""
        return any(count < 0 for _, count, _ in self.counts)


def build_quality_panel() -> QualityPanel:
    """Return the findings of the most recent run the checks covered."""
    run = SyncRun.objects.filter(quality_checked_at__isnull=False).first()
    if run is None:
        return QualityPanel(run=None, counts=[], findings=[], total=0)
    labels = dict(DataQualityFinding.Check.choices)
    # JSONField values are untyped, so coerce them.
    summary = {
        str(name): int(count) for name, count in dict(run.quality_summary).items()
    }
    counts = [
        (str(labels.get(name, name)), count, name) for name, count in summary.items()
    ]
    findings = list(DataQualityFinding.objects.filter(sync_run=run)[:PANEL_ROW_LIMIT])
    return QualityPanel(
        run=run,
        counts=counts,
        findings=findings,
        total=sum(count for count in summary.values() if count > 0),
    )
