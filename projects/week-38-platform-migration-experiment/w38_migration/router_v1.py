"""Version 1 of the ticket router: the first list with a matching word wins."""

VERSION = "1.4.0"
_WORDS = {
    "safety": {"smoke", "burning", "shock", "sparks"},
    "billing": {"invoice", "refund", "charge", "payment"},
    "delivery": {"parcel", "courier", "late", "tracking"},
    "account": {"password", "login", "email", "locked"},
}


def queues() -> list[str]:
    return list(_WORDS)


def route(text: str) -> str:
    """Return the name of the queue. Unknown tickets go to billing, for historical reasons."""
    words = set(text.lower().split())
    return next((queue for queue, known in _WORDS.items() if words & known), "billing")
