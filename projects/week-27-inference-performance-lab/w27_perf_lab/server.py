"""Serve the engine over HTTP on this machine, in its own process."""

import json
import resource
import socket
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Query
from fastapi.responses import StreamingResponse

from .engine import Engine, Settings

ROOT = Path(__file__).resolve().parent.parent
FAULTS = {
    "none": Settings(),
    "blocking": replace(Settings(), blocking=True),
    "cumulative": replace(Settings(), cumulative=True),
    "ignore-cancel": replace(Settings(), ignore_cancel=True),
}


def memory_mb(usage: resource.struct_rusage) -> float:
    """Highest memory use so far. macOS reports bytes, Linux kilobytes."""
    return usage.ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3)


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI()
    engine = Engine(settings)

    @app.post("/generate")
    async def generate(tokens: Annotated[int, Query(ge=1, le=5000)] = 50) -> StreamingResponse:
        return StreamingResponse(engine.stream(tokens), media_type="application/x-ndjson")

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        cpu = usage.ru_utime + usage.ru_stime
        busy = len(engine.active) + len(engine.waiting)
        measured: dict[str, float] = {
            "cpu_seconds": cpu,
            "memory_mb": memory_mb(usage),
            "busy": busy,
        }
        measured.update(engine.meter.counts())
        return measured

    return app


def serve(fault: str) -> None:
    """Pick a free port, print it, then serve until stopped."""
    listener = socket.create_server(("127.0.0.1", 0))
    print(json.dumps({"port": listener.getsockname()[1]}), flush=True)
    config = uvicorn.Config(create_app(FAULTS[fault]), log_level="error", access_log=False)
    uvicorn.Server(config).run(sockets=[listener])


@contextmanager
def running(fault: str) -> Iterator[str]:
    """Start the server in another process, so the load generator can't share its core or lock."""
    command = [sys.executable, "-m", "w27_perf_lab", "serve", "--fault", fault]
    # ROOT makes this work from any folder.
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, cwd=ROOT)  # noqa: S603  own code
    try:
        if process.stdout is None or not (line := process.stdout.readline()):
            raise RuntimeError("the server did not start")
        yield f"http://127.0.0.1:{json.loads(line)['port']}"
    finally:
        process.terminate()
        process.wait(timeout=20)
