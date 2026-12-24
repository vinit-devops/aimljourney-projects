"""One name for each kind of failure, and one place that says what to do about it."""

from dataclasses import dataclass
from enum import StrEnum


class ErrorClass(StrEnum):
    RATE_LIMITED = "rate_limited"
    OVERLOADED = "overloaded"
    TIMEOUT = "timeout"
    BAD_REQUEST = "bad_request"
    NOT_AUTHORIZED = "not_authorized"
    REFUSED = "refused"
    TRUNCATED = "truncated"
    INVALID_OUTPUT = "invalid_output"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Policy:
    retries: int  # Extra attempts with the same request.
    fallback: bool  # May another model be tried?
    owner: str


POLICIES = {
    ErrorClass.RATE_LIMITED: Policy(2, True, "platform"),
    ErrorClass.OVERLOADED: Policy(2, True, "provider"),
    ErrorClass.TIMEOUT: Policy(1, True, "provider"),
    ErrorClass.BAD_REQUEST: Policy(0, False, "application"),
    ErrorClass.NOT_AUTHORIZED: Policy(0, False, "platform"),
    # Sending a refused request to a more permissive model would bypass a safety decision.
    ErrorClass.REFUSED: Policy(0, False, "safety"),
    ErrorClass.TRUNCATED: Policy(0, True, "application"),
    ErrorClass.INVALID_OUTPUT: Policy(0, True, "application"),
    ErrorClass.UNKNOWN: Policy(0, False, "application"),
}


class ProviderError(Exception):
    def __init__(self, kind: ErrorClass, detail: str, seconds: float = 0.0) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.seconds = seconds  # Failed calls take time too.

    @property
    def policy(self) -> Policy:
        return POLICIES[self.kind]


def classify(status: int, stop_reason: str | None) -> ErrorClass | None:
    """Status first, because an error page has no trustworthy stop reason. None means success."""
    by_status = {
        400: ErrorClass.BAD_REQUEST,
        401: ErrorClass.NOT_AUTHORIZED,
        403: ErrorClass.NOT_AUTHORIZED,
        408: ErrorClass.TIMEOUT,
        429: ErrorClass.RATE_LIMITED,
        504: ErrorClass.TIMEOUT,
    }
    if status in by_status:
        return by_status[status]
    if status >= 500:
        return ErrorClass.OVERLOADED
    if status != 200:
        return ErrorClass.UNKNOWN
    # A cut-off or refused reply also arrives with status 200.
    return {
        "max_tokens": ErrorClass.TRUNCATED,
        "length": ErrorClass.TRUNCATED,
        "refusal": ErrorClass.REFUSED,
        "content_filter": ErrorClass.REFUSED,
    }.get(stop_reason or "")
