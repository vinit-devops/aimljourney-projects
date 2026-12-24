"""The public v1 contract, and the platform settings behind it."""

import hashlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Message(Strict):
    role: Literal["system", "user", "assistant"]
    content: Annotated[str, Field(min_length=1, max_length=20_000)]


class ChatRequest(Strict):
    model: Annotated[str, Field(description="An alias from the catalog, never a provider name")]
    messages: Annotated[list[Message], Field(min_length=1, max_length=50)]
    max_output_tokens: Annotated[int, Field(ge=1, le=4000)] = 100
    stream: bool = False
    allow_cache: bool = False

    @property
    def text(self) -> str:
        return " ".join(m.content for m in self.messages)

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json(exclude={"stream"}).encode()).hexdigest()


class Usage(Strict):
    input_tokens: int
    output_tokens: int
    cost_nanodollars: int


class ChatResponse(Strict):
    api_version: Literal["v1"] = "v1"
    id: str
    model: str
    text: str
    usage: Usage
    served_from: Literal["model", "cache", "replay"] = "model"


class ErrorBody(Strict):
    code: str
    message: str


class ErrorResponse(Strict):
    api_version: Literal["v1"] = "v1"
    error: ErrorBody


class ModelPath(Strict):
    """One way to reach a model. One dollar per million tokens is 1,000 nanodollars per token."""

    name: str
    model: str
    input_nanodollars: int
    output_nanodollars: int
    leaves_account: bool

    def cost(self, input_tokens: int, output_tokens: int) -> int:
        return input_tokens * self.input_nanodollars + output_tokens * self.output_nanodollars


class Service(Strict):
    """An entry in the service catalog."""

    alias: str
    description: str
    owner: str
    status: Literal["pilot", "live", "retiring"]
    max_output_tokens: int
    paths: list[str]


class Tenant(Strict):
    name: str
    api_key: str
    aliases: list[str]
    budget_nanodollars: int
    bucket_size: int
    refill_per_second: float
    data_must_stay: bool


class Platform(Strict):
    note: str
    paths: list[ModelPath]
    services: list[Service]
    tenants: list[Tenant]


class CatalogEntry(Strict):
    """What a tenant may know about a service. Provider names and prices stay inside."""

    alias: str
    description: str
    owner: str
    status: str
    max_output_tokens: int


class Catalog(Strict):
    api_version: Literal["v1"] = "v1"
    services: list[CatalogEntry]


def load_platform() -> Platform:
    return Platform.model_validate_json((FIXTURES / "platform.json").read_text())
