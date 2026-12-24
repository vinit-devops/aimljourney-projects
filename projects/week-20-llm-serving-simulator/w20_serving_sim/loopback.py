"""A real benchmark: an async client measuring a stub server over a real loopback socket.

The stub has no model. It sleeps between words. The measured times are real, but they describe
the stub and this laptop, never an LLM.
"""

import asyncio
import contextlib
import json
import socket
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .metrics import Timing


@dataclass(frozen=True)
class StubSettings:
    token_seconds: float = 0.002
    contention_seconds: float = 0.0002  # extra delay per other active request
    max_active: int = 32


@dataclass(frozen=True)
class Measurement:
    timings: list[Timing]
    failures: dict[str, int]
    seconds: float


def make_stub(settings: StubSettings) -> FastAPI:
    app = FastAPI()
    active = 0

    @app.post("/generate")
    async def generate(request: Request) -> Response:
        nonlocal active
        body = await request.json()
        if active >= settings.max_active:
            return JSONResponse({"error": "overloaded"}, status_code=503)
        active += 1

        async def words() -> AsyncIterator[str]:
            nonlocal active
            try:
                for number in range(int(body["max_tokens"])):
                    delay = settings.token_seconds + settings.contention_seconds * (active - 1)
                    await asyncio.sleep(delay)
                    yield f"data: {json.dumps({'token': f'word{number}'})}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                active -= 1

        return StreamingResponse(words(), media_type="text/event-stream")

    return app


@contextlib.asynccontextmanager
async def serve(app: FastAPI) -> AsyncIterator[str]:
    """Run the app on a free loopback port and yield its address."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(15):
                while not server.started:  # noqa: ASYNC110 - uvicorn exposes a flag, not an event
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            await task


async def _one(client: httpx.AsyncClient, tokens: int) -> Timing | str:
    issued = time.perf_counter()
    arrived: list[float] = []
    try:
        async with client.stream("POST", "/generate", json={"max_tokens": tokens}) as response:
            if response.status_code != 200:
                return f"HTTP {response.status_code}"
            async for line in response.aiter_lines():
                if line == "data: [DONE]":
                    return Timing(issued, arrived) if arrived else "empty answer"
                if line.startswith("data: "):
                    arrived.append(time.perf_counter())
    except httpx.HTTPError as exc:
        return type(exc).__name__
    # A stream that stops early must not count as a fast success.
    return "truncated stream"


async def benchmark(
    url: str, concurrency: int, requests: int, tokens: int, warmup: int = 2
) -> Measurement:
    """Closed loop: `concurrency` workers share one list of requests until it is empty."""
    if min(concurrency, requests, tokens) < 1:
        raise ValueError("concurrency, requests and tokens must be at least 1")
    timings: list[Timing] = []
    failures: dict[str, int] = {}
    remaining = iter(range(requests))
    # The default pool limit would queue inside the client and be blamed on the server.
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=url, limits=limits, timeout=30) as client:
        for _ in range(warmup):
            await _one(client, tokens)

        async def worker() -> None:
            for _ in remaining:
                outcome = await _one(client, tokens)
                if isinstance(outcome, Timing):
                    timings.append(outcome)
                else:
                    failures[outcome] = failures.get(outcome, 0) + 1

        started = time.perf_counter()
        async with asyncio.TaskGroup() as group:
            for _ in range(concurrency):
                group.create_task(worker())
        seconds = time.perf_counter() - started
    return Measurement(timings, failures, seconds)
