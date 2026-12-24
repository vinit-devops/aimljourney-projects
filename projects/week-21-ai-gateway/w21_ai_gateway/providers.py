"""What the gateway expects from a provider, and a scripted fake that fails on command."""

import asyncio
from collections import deque
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Literal, Protocol

from .contracts import ChatRequest

Fault = Literal["ok", "unavailable", "hang", "reject", "break"]


class ProviderDown(Exception):
    """The provider failed. Another path may succeed with the same request."""


class ProviderRejected(Exception):
    """The provider says the request itself is wrong. Repeating it elsewhere will not help."""


@dataclass(frozen=True)
class Tokens:
    """Sent once at the end of a stream, with the numbers the provider will bill."""

    input: int
    output: int


Chunk = str | Tokens


class Provider(Protocol):
    def stream(self, request: ChatRequest) -> AsyncGenerator[Chunk]: ...


def count_tokens(text: str) -> int:
    """A crude stand-in for a tokenizer: one token per word."""
    return len(text.split())


@dataclass
class ScriptedProvider:
    """FAKE MODEL. Echoes a fixed answer and takes its next fault from a list."""

    answer: str
    faults: deque[Fault] = field(default_factory=deque)
    calls: int = 0
    gate: asyncio.Event | None = None

    async def stream(self, request: ChatRequest) -> AsyncGenerator[Chunk]:
        self.calls += 1
        fault = self.faults.popleft() if self.faults else "ok"
        if self.gate:
            await self.gate.wait()
        if fault == "unavailable":
            raise ProviderDown("HTTP 503")
        if fault == "reject":
            raise ProviderRejected("the provider refused this content")
        if fault == "hang":
            await asyncio.sleep(3600)
        words = self.answer.split()[: request.max_output_tokens]
        for number, word in enumerate(words):
            if fault == "break" and number == 3:
                raise ProviderDown("connection lost in the middle of the answer")
            yield word + " "
        yield Tokens(count_tokens(request.text), len(words))
