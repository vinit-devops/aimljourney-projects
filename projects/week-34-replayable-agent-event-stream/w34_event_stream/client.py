"""A small SSE client that remembers its place, plus a way to call the app without a socket.

httpx's ASGITransport collects the whole response before returning it, so it can't show a
connection breaking halfway. AsgiStream speaks ASGI directly and can hang up at any moment.
"""

import asyncio
import json
from collections.abc import AsyncIterator, MutableMapping
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Self

from fastapi import FastAPI

from .schema import TERMINAL, Json


@dataclass
class Frame:
    id: int | None = None
    event: str = "message"
    data: str = ""
    comment: bool = False


@dataclass
class SseParser:
    """Turns chunks into frames, wherever the network cut them. Expects LF line endings."""

    buffer: str = ""

    def feed(self, chunk: str) -> list[Frame]:
        self.buffer += chunk
        *complete, self.buffer = self.buffer.split("\n\n")
        return [self._parse(block) for block in complete]

    def _parse(self, block: str) -> Frame:
        frame, data = Frame(comment=block.startswith(":")), []
        for line in block.split("\n"):
            name, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if name == "id":
                frame.id = int(value)
            elif name == "event":
                frame.event = value
            elif name == "data":
                data.append(value)
        frame.data = "\n".join(data)
        return frame


class AsgiStream:
    """One GET request whose body arrives chunk by chunk."""

    def __init__(self, app: FastAPI, path: str, headers: dict[str, str], query: str = "") -> None:
        self.app = app
        self.scope: Json = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
        }
        # One slot stands in for a full socket buffer: the server waits for a slow reader.
        self.chunks: asyncio.Queue[str | None] = asyncio.Queue(1)
        self.started, self.hung_up = asyncio.Event(), asyncio.Event()
        self.status = 0
        self.requested = False

    async def _receive(self) -> Json:
        if not self.requested:
            self.requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self.hung_up.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.started.set()
            return
        if message.get("body"):
            await self.chunks.put(message["body"].decode())
        if not message.get("more_body"):
            await self.chunks.put(None)

    async def __aenter__(self) -> Self:
        self.task = asyncio.create_task(self.app(self.scope, self._receive, self._send))
        waiting = asyncio.create_task(self.started.wait())
        await asyncio.wait({self.task, waiting}, return_when=asyncio.FIRST_COMPLETED)
        waiting.cancel()
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.hung_up.set()
        while not self.task.done():  # Free a server that is blocked on a full buffer.
            while not self.chunks.empty():
                self.chunks.get_nowait()
            await asyncio.sleep(0)
        await self.task

    async def frames(self) -> AsyncIterator[Frame]:
        parser = SseParser()
        while (chunk := await self.chunks.get()) is not None:
            for item in parser.feed(chunk):
                yield item


@dataclass
class Transcript:
    ids: list[int] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)
    data: list[Json] = field(default_factory=list)
    connections: int = 0
    resets: int = 0
    lagged: int = 0

    def gaps(self) -> int:
        return len(set(range(1, max(self.ids, default=0) + 1)) - set(self.ids))

    def duplicates(self) -> int:
        return len(self.ids) - len(set(self.ids))


async def follow(
    app: FastAPI,
    run_id: str,
    token: str,
    drop_after: int | None = None,
    version: int = 2,
    patience: int = 5,
) -> Transcript:
    """Read a run to its end, reconnecting with Last-Event-ID as a browser would.

    Gives up after `patience` heartbeats in a row without an event, so a stream that lost its
    ending fails a test in a moment instead of waiting for ever.
    """
    seen, last_id = Transcript(), 0
    quiet = 0
    while True:
        seen.connections += 1
        headers = {"Authorization": f"Bearer {token}"}
        if last_id:
            headers["Last-Event-ID"] = str(last_id)
        path = f"/runs/{run_id}/events"
        async with AsgiStream(app, path, headers, f"version={version}") as response:
            if response.status != 200:
                return seen
            received = 0
            async for item in response.frames():
                quiet = quiet + 1 if item.comment else 0
                if quiet >= patience:
                    return seen
                if item.comment:
                    continue
                last_id = item.id or last_id
                seen.kinds.append(item.event)
                seen.data.append(json.loads(item.data))
                seen.resets += item.event == "stream.reset"
                seen.lagged += item.event == "stream.lagged"
                if item.event == "stream.closed":
                    return seen
                if item.id is not None and item.event != "stream.reset":
                    seen.ids.append(item.id)
                if item.event in TERMINAL:
                    return seen
                received += 1
                if received == drop_after:
                    break  # Leaving the block hangs up, like a train entering a tunnel.
