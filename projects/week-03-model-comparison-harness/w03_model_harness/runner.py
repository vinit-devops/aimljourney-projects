"""Get one valid answer from one provider: bounded retries, strict checks, one repair."""

import json
from dataclasses import dataclass, field

from pydantic import ValidationError

from .contracts import Provider, Reply, Request, Triage
from .errors import ErrorClass, ProviderError

# Example prices in USD per million tokens: (input, output). Not any real provider's prices.
PRICES = {"aster": (3.0, 15.0), "birch": (0.8, 4.0), "cedar": (0.1, 0.4)}


@dataclass
class Outcome:
    """Everything one ticket cost, including calls that failed."""

    answer: Triage | None = None
    error: ErrorClass | None = None
    seconds: float = 0.0
    usd: float = 0.0
    calls: int = 0
    rejections: list[str] = field(default_factory=list)
    repaired: bool = False
    path: list[str] = field(default_factory=list)


def find_problems(json_text: str, ticket_text: str) -> tuple[Triage | None, list[str]]:
    """Check shape with Pydantic, then check a fact the schema cannot express."""
    try:
        answer = Triage.model_validate(json.loads(json_text))
    except json.JSONDecodeError as exc:
        return None, [f"not JSON: {exc.msg}"]
    except ValidationError as exc:
        return None, [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    if answer.order_id and answer.order_id not in ticket_text:
        return None, [f"order_id: {answer.order_id} does not appear in the ticket"]
    return answer, []


async def _call(provider: Provider, request: Request, outcome: Outcome) -> Reply:
    """Retry only what the taxonomy allows, waiting 0.5 s then 1 s on the simulated clock."""
    attempt = 0
    while True:
        outcome.calls += 1
        try:
            reply = await provider.complete(request.model_copy(update={"attempt": attempt}))
        except ProviderError as exc:
            outcome.seconds += exc.seconds
            if attempt >= exc.policy.retries:
                raise
            outcome.seconds += 0.5 * 2**attempt
            attempt += 1
            continue
        outcome.seconds += reply.seconds
        price_in, price_out = PRICES.get(provider.name, (0.0, 0.0))
        outcome.usd += (reply.input_tokens * price_in + reply.output_tokens * price_out) / 1e6
        return reply


async def triage(provider: Provider, request_id: str, text: str, repair: bool = True) -> Outcome:
    outcome = Outcome(path=[provider.name])
    request = Request(request_id=request_id, text=text)
    try:
        for may_repair in (repair, False):
            reply = await _call(provider, request, outcome)
            answer, problems = find_problems(reply.json_text, text)
            if answer:
                outcome.answer, outcome.repaired = answer, bool(outcome.rejections)
                return outcome
            outcome.rejections += problems
            if not may_repair:
                break
            request = request.model_copy(update={"problems": problems})
        outcome.error = ErrorClass.INVALID_OUTPUT
    except ProviderError as exc:
        outcome.error = exc.kind
    return outcome
