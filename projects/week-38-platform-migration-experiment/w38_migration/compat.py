"""The version 1 interface on top of version 2. Old callers keep working while they move."""

import warnings
from collections import Counter

from . import router_v2

VERSION = "1.5.0"  # Same interface as 1.4.0, so not a major release.
calls: Counter[str] = Counter()  # Who still depends on us? Remove the shim when this stays empty.


def _deprecated(name: str, instead: str) -> None:
    calls[name] += 1
    warnings.warn(f"{name} goes away in 3.0.0, use {instead}", DeprecationWarning, stacklevel=3)


def queues() -> list[str]:
    _deprecated("queues()", "router_v2.QUEUES")
    return list(router_v2.QUEUES)


def route(text: str) -> str:
    _deprecated("route(text)", "router_v2.route(ticket).queue")
    if not text.strip():
        return "billing"  # Version 1 accepted empty text, and callers rely on it.
    return router_v2.route(text).queue
