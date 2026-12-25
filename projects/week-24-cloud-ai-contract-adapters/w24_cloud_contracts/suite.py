"""The contract suite. An adapter that passes may be used wherever `CloudModel` is expected."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from .contracts import (
    CloudModel,
    Document,
    EmbedRequest,
    GenerateReply,
    GenerateRequest,
    ManagedSearch,
    Message,
    ProviderError,
    SuppliedDocuments,
    Unsupported,
)

Connect = Callable[[str], CloudModel]  # scenario name to adapter
QUESTION = GenerateRequest(
    messages=(Message(role="user", text="How long can I return a coffee machine?"),),
    system="Answer in one sentence.",
)
DOCUMENTS = SuppliedDocuments(
    documents=(Document(title="returns_policy.txt", text="Café machines: 30 days."),)
)
SEARCH = ManagedSearch(
    datastore="projects/example-project/locations/eu/collections/default_collection/dataStores/help"
)
# The recorded grounded answers say this. The accent makes byte and character offsets differ.
CITED_SENTENCE = "Café machines can be returned within 30 days."


def grounded_request(model: CloudModel) -> GenerateRequest:
    source = DOCUMENTS if "cite_supplied_documents" in model.capabilities else SEARCH
    return QUESTION.model_copy(update={"grounding": source})


async def _ask(connect: Connect, scenario: str) -> GenerateReply:
    return await connect(scenario).generate(QUESTION)


async def complete_answer(connect: Connect) -> bool:
    r = await _ask(connect, "answer")
    return r.finish == "complete" and bool(r.text) and r.usage.output_tokens > 0


async def truncation_is_visible(connect: Connect) -> bool:
    r = await _ask(connect, "truncated")
    return r.finish == "length" and bool(r.text)


async def blocked_answer_has_no_text(connect: Connect) -> bool:
    r = await _ask(connect, "blocked_answer")
    return r.finish == "blocked" and r.text == "" and any(x.blocked for x in r.safety.ratings)


async def blocked_prompt_is_not_an_error(connect: Connect) -> bool:
    r = await _ask(connect, "blocked_prompt")
    return r.finish == "blocked" and r.text == "" and r.usage.output_tokens == 0


async def unknown_finish_is_other(connect: Connect) -> bool:
    r = await _ask(connect, "new_finish_reason")
    return r.finish == "other" and bool(r.provider_finish)


async def citations_count_characters(connect: Connect) -> bool:
    model = connect("grounded")
    r = await model.generate(grounded_request(model))
    return bool(r.citations) and all(r.text[c.start : c.end] == CITED_SENTENCE for c in r.citations)


async def silence_is_not_safe(connect: Connect) -> bool:
    r = await _ask(connect, "no_safety_data")
    return not r.safety.assessed and r.safety.ratings == ()


async def missing_capability_fails_first(connect: Connect) -> bool:
    model = connect("answer")
    refused = 0
    for name, source in (
        ("cite_supplied_documents", DOCUMENTS),
        ("cite_managed_search", SEARCH),
    ):
        try:
            await model.generate(QUESTION.model_copy(update={"grounding": source}))
        except Unsupported:
            refused += 1
            if name in model.capabilities:
                return False
        else:
            if name not in model.capabilities:
                return False
    return refused > 0 or {"cite_supplied_documents", "cite_managed_search"} <= model.capabilities


def failure(scenario: str, kind: str, retryable: bool) -> Callable[[Connect], Awaitable[bool]]:
    async def check(connect: Connect) -> bool:
        try:
            await _ask(connect, scenario)
        except ProviderError as exc:
            return exc.kind == kind and exc.retryable is retryable
        return False

    return check


async def embeddings_keep_order_and_length(connect: Connect) -> bool:
    model = connect("answer")
    texts = tuple(f"text number {n}" for n in range(7))
    many = await model.embed(EmbedRequest(texts=texts, task="document"))
    last = await model.embed(EmbedRequest(texts=texts[-1:], task="document"))
    unit = all(abs(sum(v * v for v in vector) - 1) < 1e-9 for vector in many.vectors)
    sizes = {len(vector) for vector in many.vectors}
    return (
        len(many.vectors) == 7 and sizes == {256} and unit and many.vectors[-1] == last.vectors[0]
    )


CHECKS: dict[str, Callable[[Connect], Awaitable[bool]]] = {
    "a complete answer has text and usage": complete_answer,
    "a cut-off answer says so": truncation_is_visible,
    "a blocked answer carries no text": blocked_answer_has_no_text,
    "a blocked prompt is a result, not an error": blocked_prompt_is_not_an_error,
    "an unknown finish reason becomes 'other'": unknown_finish_is_other,
    "citation offsets count characters": citations_count_characters,
    "missing safety data is not reported as safe": silence_is_not_safe,
    "a missing capability fails before sending": missing_capability_fails_first,
    "throttling can be retried": failure("throttled", "rate_limited", True),
    "missing rights cannot be retried": failure("forbidden", "forbidden", False),
    "a damaged reply is an error": failure("damaged", "bad_reply", False),
    "an error page is an error": failure("error_page", "unavailable", True),
    "embeddings keep order, size and unit length": embeddings_keep_order_and_length,
}


@dataclass(frozen=True)
class Result:
    name: str
    passed: bool
    detail: str = ""


async def run_suite(connect: Connect) -> list[Result]:
    """Any unexpected exception fails that check and lets the others run."""
    results: list[Result] = []
    for name, check in CHECKS.items():
        try:
            results.append(Result(name, await check(connect)))
        except Exception as exc:
            results.append(Result(name, False, f"{type(exc).__name__}: {exc}"))
    return results
