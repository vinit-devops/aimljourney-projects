"""Send easy tickets to the cheap model and the rest to the careful one."""

import re

from .contracts import Provider
from .errors import POLICIES
from .runner import Outcome, triage

TOPICS = {
    "delivery": r"parcel|deliver|driver|pickup|arriv",
    "billing": r"charge|invoice|refund|fee|payment",
    "account": r"password|sign in|profile|account",
    "damage": r"broken|crushed|damag|leaking",
}


def looks_easy(text: str) -> bool:
    """One recognisable topic and nothing urgent. Uses only what is known before the call."""
    topics = sum(bool(re.search(p, text, re.I)) for p in TOPICS.values())
    urgent = re.search(r"today|tomorrow|twice|broken|stranger|leaking|someone", text, re.I)
    return topics == 1 and not urgent and len(text) < 100


async def route(cheap: Provider, strong: Provider, request_id: str, text: str) -> Outcome:
    if not looks_easy(text):
        return await triage(strong, request_id, text)
    # A repair costs a call and often fails on the cheap model, so go straight to the strong one.
    first = await triage(cheap, request_id, text, repair=False)
    if first.answer or not (first.error and POLICIES[first.error].fallback):
        return first
    second = await triage(strong, request_id, text)
    second.seconds += first.seconds
    second.usd += first.usd
    second.calls += first.calls
    second.path = first.path + second.path
    return second
