"""The provider-neutral contract. No field here is named after a vendor's API."""

from collections.abc import Sequence
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Finish = Literal["complete", "length", "blocked", "other"]
Level = Literal["negligible", "low", "medium", "high"]
Harm = Literal["hate", "harassment", "sexual", "dangerous", "other"]
Capability = Literal[
    "generate",
    "cite_supplied_documents",
    "cite_managed_search",
    "safety_ratings",
    "embed",
    "embed_for_task",
    "embed_in_batches",
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Message(Contract):
    role: Literal["user", "assistant"]
    text: Annotated[str, Field(min_length=1)]


class Document(Contract):
    title: str
    text: Annotated[str, Field(min_length=1)]


class SuppliedDocuments(Contract):
    """We send the documents and expect citations into them."""

    kind: Literal["documents"] = "documents"
    documents: Annotated[tuple[Document, ...], Field(min_length=1)]


class ManagedSearch(Contract):
    """The provider searches a data store that was set up beforehand."""

    kind: Literal["search"] = "search"
    datastore: str


class GenerateRequest(Contract):
    messages: Annotated[tuple[Message, ...], Field(min_length=1)]
    system: str | None = None
    max_output_tokens: Annotated[int, Field(gt=0)] = 512
    temperature: Annotated[float, Field(ge=0, le=1)] = 0.2
    grounding: SuppliedDocuments | ManagedSearch | None = None


class Citation(Contract):
    """`start` and `end` count characters of `text` in the reply, end exclusive."""

    start: int
    end: int
    title: str
    uri: str | None = None
    quote: str | None = None


class Rating(Contract):
    harm: Harm
    level: Level
    blocked: bool


class Safety(Contract):
    """`assessed` is False when the provider said nothing. Silence does not mean safe."""

    assessed: bool
    ratings: tuple[Rating, ...] = ()


class Usage(Contract):
    input_tokens: int
    output_tokens: int


class Loss(Contract):
    """Something the translation could not carry across."""

    field: str
    reason: str


class GenerateReply(Contract):
    text: str
    finish: Finish
    provider_finish: str
    usage: Usage
    citations: tuple[Citation, ...] = ()
    safety: Safety
    losses: tuple[Loss, ...] = ()


class EmbedRequest(Contract):
    texts: Annotated[tuple[str, ...], Field(min_length=1)]
    task: Literal["query", "document"]
    dimensions: Annotated[int, Field(gt=0)] = 256


class EmbedReply(Contract):
    vectors: tuple[tuple[float, ...], ...]
    input_tokens: int
    calls: int
    losses: tuple[Loss, ...] = ()


ErrorKind = Literal[
    "rate_limited", "unavailable", "timeout", "forbidden", "invalid", "not_found", "bad_reply"
]


class ProviderError(Exception):
    def __init__(self, kind: ErrorKind, provider: str, detail: str) -> None:
        super().__init__(f"{provider}: {kind}: {detail}")
        self.kind = kind
        self.retryable = kind in ("rate_limited", "unavailable", "timeout")


class Unsupported(Exception):
    """Raised before any request is sent, so nobody pays for a silently weaker answer."""

    def __init__(self, provider: str, capability: str) -> None:
        super().__init__(f"{provider} adapter does not support {capability}")
        self.capability = capability


class CloudModel(Protocol):
    """The port. Application code depends on this and on nothing below it."""

    @property
    def name(self) -> str: ...
    @property
    def capabilities(self) -> frozenset[Capability]: ...
    async def generate(self, request: GenerateRequest) -> GenerateReply: ...
    async def embed(self, request: EmbedRequest) -> EmbedReply: ...


def kind_for_status(status: int) -> ErrorKind:
    known: dict[int, ErrorKind] = {
        401: "forbidden",
        403: "forbidden",
        404: "not_found",
        408: "timeout",
        429: "rate_limited",
        504: "timeout",
    }
    # 424 is Bedrock's "the model failed", which belongs with server trouble.
    return known.get(status, "unavailable" if status >= 500 or status == 424 else "invalid")


def unit_length(vector: Sequence[float]) -> tuple[float, ...]:
    """Scale to length 1 ourselves, so cosine scores mean the same for every provider."""
    size = sum(v * v for v in vector) ** 0.5
    if size == 0:
        raise ValueError("an embedding cannot be all zeros")
    return tuple(v / size for v in vector)
