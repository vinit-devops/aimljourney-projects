"""A stand-in for an inference engine: real CPU work, real batching, no language model.

One step gives every active request one token, as continuous batching does in vLLM. The work is
SHA-256 over a large block, which uses a processor core and releases Python's global lock, as
native inference code does. Three switches turn known mistakes on, so they can be measured.
"""

import asyncio
import hashlib
import json
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, fields

BLOCK = b"x" * 2_000_000  # one unit of work is one hash of this block


@dataclass(frozen=True)
class Settings:
    max_batch: int = 8
    step_units: int = 4  # work per step whatever the batch size
    request_units: int = 1  # extra work per request in the step
    prefill_units: int = 10  # reading one prompt
    prepare_units: int = 40  # work before the engine, such as parsing a document
    blocking: bool = False  # mistake 1: prepare on the event loop
    cumulative: bool = False  # mistake 2: every event repeats the whole text so far
    ignore_cancel: bool = False  # mistake 3: carry on after the client has left


@dataclass
class Meter:
    """Counts work, and on which thread it ran. Counts are the same on every machine."""

    loop_thread: int = field(default_factory=threading.get_ident)
    loop_units: int = 0
    worker_units: int = 0
    tokens: int = 0
    wasted_tokens: int = 0  # made for a client that had already gone
    bytes_sent: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def burn(self, units: int) -> None:
        for _ in range(units):
            hashlib.sha256(BLOCK).digest()
        with self.lock:  # several workers may finish at the same moment
            if threading.get_ident() == self.loop_thread:
                self.loop_units += units
            else:
                self.worker_units += units

    def counts(self) -> dict[str, int]:
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name != "lock"}


@dataclass
class Request:
    tokens_left: int
    out: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)
    gone: bool = False
    made: int = 0


class Writer:
    """Turns tokens into newline-separated JSON events."""

    def __init__(self, cumulative: bool) -> None:
        self.cumulative, self.text = cumulative, ""

    def event(self, token: str) -> bytes:
        if not self.cumulative:
            return json.dumps({"text": token}).encode() + b"\n"
        self.text += token
        return json.dumps({"text": self.text}).encode() + b"\n"


class Engine:
    def __init__(self, settings: Settings) -> None:
        self.settings, self.meter = settings, Meter()
        self.waiting: list[Request] = []
        self.active: list[Request] = []
        self._runner: asyncio.Task[None] | None = None

    async def prepare(self) -> None:
        if self.settings.blocking:
            self.meter.burn(self.settings.prepare_units)  # nothing else can run meanwhile
        else:
            await asyncio.to_thread(self.meter.burn, self.settings.prepare_units)

    async def stream(self, tokens: int) -> AsyncIterator[bytes]:
        await self.prepare()
        request = Request(tokens)
        self.waiting.append(request)
        if self._runner is None or self._runner.done():
            self._runner = asyncio.create_task(self._run())
        writer = Writer(self.settings.cumulative)
        try:
            while (token := await request.out.get()) is not None:
                event = writer.event(token)
                self.meter.bytes_sent += len(event)
                yield event
        finally:  # also reached when the client disconnects or the task is cancelled
            request.gone = True

    async def _run(self) -> None:
        s = self.settings
        while self.waiting or self.active:
            if not s.ignore_cancel:
                self.active = [r for r in self.active if not r.gone]
                self.waiting = [r for r in self.waiting if not r.gone]
            room = s.max_batch - len(self.active)
            joining, self.waiting = self.waiting[:room], self.waiting[room:]
            self.active += joining
            if not self.active:
                continue
            units = s.step_units + s.request_units * len(self.active)
            await asyncio.to_thread(self.meter.burn, units + s.prefill_units * len(joining))
            for request in self.active:
                request.made += 1
                request.tokens_left -= 1
                self.meter.tokens += 1
                self.meter.wasted_tokens += request.gone
                request.out.put_nowait(f"word{request.made} ")
                if request.tokens_left == 0:
                    request.out.put_nowait(None)
            self.active = [r for r in self.active if r.tokens_left > 0]
