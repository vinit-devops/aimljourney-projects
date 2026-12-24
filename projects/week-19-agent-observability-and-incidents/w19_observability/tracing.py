"""A small tracer: spans, context that follows async tasks, and headers for other processes."""

import hashlib
import hmac
import random
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

Value = str | int | float
Headers = dict[str, str]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
TRACEPARENT = re.compile(r"([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?")

# An allowlist: a new attribute stays out of the telemetry until somebody decides about it.
ALLOWED = {
    "gen_ai.operation.name",
    "gen_ai.request.model",
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "gen_ai.prompt.version",
    "gen_ai.tool.name",
    "tenant.id",
    "run.outcome",
    "queue.wait_s",
    "process.role",
}
PSEUDONYMS = {"enduser.id"}  # useful for grouping, so replaced instead of dropped


@dataclass(frozen=True)
class Link:
    """The two IDs that a child needs from its parent."""

    trace_id: str
    span_id: str


@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str
    parent_id: str
    start: float
    end: float = 0.0
    error: str = ""
    attributes: dict[str, Value] = field(default_factory=dict)

    @property
    def link(self) -> Link:
        return Link(self.trace_id, self.span_id)

    @property
    def seconds(self) -> float:
        return self.end - self.start


# Each asyncio task gets a copy of these, so concurrent runs can't mix up their parents.
_current: ContextVar[Link | None] = ContextVar("current_span", default=None)
_tenant: ContextVar[str] = ContextVar("tenant", default="")


@contextmanager
def tenant(name: str) -> Iterator[None]:
    """Every span started inside carries this tenant, without passing it through each call."""
    token = _tenant.set(name)
    try:
        yield
    finally:
        _tenant.reset(token)


def inject() -> Headers:
    """Describe the current context as text. A queue carries text, not context variables."""
    link = _current.get()
    headers = {"traceparent": f"00-{link.trace_id}-{link.span_id}-01"} if link else {}
    return {**headers, "baggage": f"tenant={_tenant.get()}"} if _tenant.get() else headers


def extract(headers: Headers) -> tuple[Link | None, str]:
    """Read the headers of a message. Broken ones start a new trace and never raise."""
    match = TRACEPARENT.fullmatch(headers.get("traceparent", ""))
    link = None
    if match:
        version, trace_id, span_id, _, extra = match.groups()
        valid = version != "ff" and int(trace_id, 16) and int(span_id, 16)
        if valid and not (version == "00" and extra):
            link = Link(trace_id, span_id)
    owner = re.search(r"(?:^|,)\s*tenant=([^,;\s]+)", headers.get("baggage", ""))
    return link, owner[1] if owner else ""


class Tracer:
    def __init__(
        self,
        export: Callable[[Span], None],
        clock: Callable[[], float] = time.time,
        ids: random.Random | None = None,
        key: bytes = b"example key, rotate it",
    ) -> None:
        self._export = export
        self._clock = clock
        self._ids = ids or random.SystemRandom()
        self._key = key

    def _new(self, name: str, parent: Link | None, start: float) -> Span:
        trace_id = parent.trace_id if parent else f"{self._ids.getrandbits(128) or 1:032x}"
        span_id = f"{self._ids.getrandbits(64) or 1:016x}"
        return Span(name, trace_id, span_id, parent.span_id if parent else "", start)

    def _finish(self, span: Span, end: float) -> None:
        span.end = end
        if _tenant.get():
            span.attributes.setdefault("tenant.id", _tenant.get())
        span.attributes = self.redact(span.attributes)
        self._export(span)

    def redact(self, attributes: dict[str, Value]) -> dict[str, Value]:
        """Runs before export, so sensitive values never reach a file or another service."""
        kept: dict[str, Value] = {}
        for name, value in attributes.items():
            if name in PSEUDONYMS:
                code = hmac.new(self._key, str(value).encode(), hashlib.sha256).hexdigest()
                kept[name] = f"user-{code[:10]}"
            elif name in ALLOWED:
                kept[name] = EMAIL.sub("[email]", value) if isinstance(value, str) else value
        return kept

    @contextmanager
    def span(self, name: str, remote: Link | None = None, **attributes: Value) -> Iterator[Span]:
        """Open a span below the current one, or below a parent from another process."""
        span = self._new(name, remote or _current.get(), self._clock())
        span.attributes.update({k.replace("__", "."): v for k, v in attributes.items()})
        token = _current.set(span.link)
        try:
            yield span
        except BaseException as exc:
            span.error = type(exc).__name__  # the type only: messages often quote user input
            raise
        finally:
            _current.reset(token)
            self._finish(span, self._clock())

    def record(
        self,
        name: str,
        start: float,
        end: float,
        parent: Link | None = None,
        attributes: dict[str, Value] | None = None,
        error: str = "",
    ) -> Span:
        """Add a span whose times are already known. The simulation uses this."""
        span = self._new(name, parent, start)
        span.error = error
        span.attributes = dict(attributes or {})
        self._finish(span, end)
        return span
