"""Which release and commit this process is running."""

from dataclasses import dataclass

from django.conf import settings

SHORT_COMMIT_LENGTH = 7


@dataclass(frozen=True, slots=True)
class BuildInfo:
    """The version and commit baked into the running image."""

    version: str
    commit: str

    @property
    def short_commit(self) -> str:
        """Return the first seven characters of the commit, or ``""``."""
        return self.commit[:SHORT_COMMIT_LENGTH]

    @property
    def label(self) -> str:
        """Return a one-line description, such as ``1.2.3 (0ff8ff8)``."""
        if self.short_commit:
            return f"{self.version} ({self.short_commit})"
        return self.version


def get_build_info() -> BuildInfo:
    """Read the running version and commit from settings."""
    return BuildInfo(version=settings.APP_VERSION, commit=settings.APP_COMMIT)
