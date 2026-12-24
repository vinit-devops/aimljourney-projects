"""A scripted streaming server on a real loopback socket.

It speaks just enough HTTP/1.1 for httpx to read server-sent events. There is no model: each
scenario is a fixed script, so failures happen exactly where a test wants them.
"""

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal

WORDS = "Your parcel is at the depot and will arrive on Friday before noon .".split()
Ending = Literal["done", "stall", "drop", "garbage", "error"]


@dataclass(frozen=True)
class Scenario:
    status: int = 200
    tokens: int = 12
    ending: Ending = "done"
    gap_seconds: float = 0.0
    padding: int = 0  # Extra bytes per event, to fill network buffers quickly.


SCENARIOS = {
    "complete": Scenario(),
    "endless": Scenario(tokens=1_000_000, gap_seconds=0.001),
    "silent": Scenario(tokens=0, ending="stall"),
    "stalls": Scenario(tokens=3, ending="stall"),
    "drops": Scenario(tokens=5, ending="drop"),
    "garbage": Scenario(tokens=2, ending="garbage"),
    "fails": Scenario(tokens=4, ending="error"),
    "overloaded": Scenario(status=503),
    "refused": Scenario(status=400),
    "bulky": Scenario(tokens=400, padding=65_536),
}


@dataclass
class ServerLog:
    open_streams: int = 0
    peak_streams: int = 0
    abandoned: int = 0  # Streams the client closed before the script ended.
    events_sent: int = 0
    idle: asyncio.Event = field(default_factory=asyncio.Event)
    handlers: set[asyncio.Task[None]] = field(default_factory=set)


def _event(data: dict[str, object]) -> bytes:
    return f"data: {json.dumps(data)}\n\n".encode()


async def _play(
    script: Scenario, writer: asyncio.StreamWriter, client_left: asyncio.Task[bytes], log: ServerLog
) -> bool:
    """Send one scripted reply. Returns False when the client left before the end."""
    phrase = {200: "OK", 400: "Bad Request", 503: "Service Unavailable"}[script.status]
    head = f"HTTP/1.1 {script.status} {phrase}\r\nContent-Type: text/event-stream\r\n"
    writer.write(f"{head}Connection: close\r\n\r\n".encode())
    if script.status != 200:
        await writer.drain()
        return True
    for i in range(script.tokens):
        text = (" " if i else "") + WORDS[i % len(WORDS)]
        writer.write(_event({"type": "delta", "text": text, "padding": "x" * script.padding}))
        await writer.drain()  # Pauses here while the client's buffers are full.
        log.events_sent += 1
        if script.gap_seconds:
            await asyncio.wait({client_left}, timeout=script.gap_seconds)
        if client_left.done():
            return False
    if script.ending == "stall":
        await client_left
        return False
    last = {
        "done": _event({"type": "done", "output_tokens": script.tokens}),
        "error": _event({"type": "error", "message": "worker restarted"}),
        "garbage": b'data: {"type": "del\n\n',
        "drop": b"",
    }
    writer.write(last[script.ending])
    await writer.drain()
    return True


@contextlib.asynccontextmanager
async def scripted_server() -> AsyncIterator[tuple[str, ServerLog]]:
    log = ServerLog()
    log.idle.set()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if task := asyncio.current_task():
            log.handlers.add(task)
        log.open_streams += 1
        log.peak_streams = max(log.peak_streams, log.open_streams)
        log.idle.clear()
        client_left: asyncio.Task[bytes] | None = None
        finished = False
        try:
            path = (await reader.readuntil(b"\r\n\r\n")).split()[1].decode()
            # The next read only returns once the client closes the connection.
            client_left = asyncio.create_task(reader.read())
            finished = await _play(SCENARIOS[path.strip("/")], writer, client_left, log)
        except (ConnectionError, asyncio.IncompleteReadError):
            finished = False
        finally:
            log.abandoned += not finished
            if client_left:
                client_left.cancel()
                await asyncio.gather(client_left, return_exceptions=True)
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()
            log.open_streams -= 1
            if not log.open_streams:
                log.idle.set()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", log
    finally:
        server.close()
        # A client that left its streams open would hang here, which is what a leak looks like.
        async with asyncio.timeout(5):
            await asyncio.gather(*log.handlers, return_exceptions=True)
