"""Errors raised by the CFBD client."""

from datetime import datetime


class CfbdError(Exception):
    """Base class for every CFBD client failure."""


class CfbdNotConfiguredError(CfbdError):
    """No CFBD API key is set, so no request was sent."""


class CfbdQuotaExhaustedError(CfbdError):
    """The monthly quota is spent. Nothing is sent until it resets."""

    def __init__(self, exhausted_until: datetime) -> None:
        """Remember when the quota is expected to reset."""
        super().__init__(f"CFBD quota exhausted until {exhausted_until}")
        self.exhausted_until = exhausted_until


class CfbdRequestError(CfbdError):
    """A request failed for good: a 4xx, a body that is not JSON or retries ran out."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        """Keep the HTTP status, when a response arrived."""
        super().__init__(message)
        self.status_code = status_code


class CfbdNoContentError(CfbdRequestError):
    """CFBD answered HTTP 204: it has no data for this request.

    Not a failure and not worth a retry. The call counts against the quota and
    is logged as OK with status 204. A subclass of ``CfbdRequestError`` so callers
    that do not expect it fail as they always did.
    """


class CfbdBudgetPausedError(CfbdError):
    """The monthly budget guard paused this work to save calls for essential syncs."""

    def __init__(self, used: int, limit: int) -> None:
        """Remember how much of the quota is used."""
        super().__init__(
            f"CFBD budget guard paused this sync ({used} of {limit} calls used)"
        )
        self.used = used
        self.limit = limit
