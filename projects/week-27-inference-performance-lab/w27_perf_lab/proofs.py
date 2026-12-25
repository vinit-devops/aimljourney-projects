"""Show each problem with counts, which come out the same on every machine."""

import asyncio
import threading
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import pairwise

from .engine import Engine, Settings, Writer


async def _drain(engine: Engine, tokens: int) -> None:
    async for _ in engine.stream(tokens):
        pass


def loop_work(blocking: bool, requests: int = 6) -> tuple[int, int]:
    """Units of work done on the event loop and on worker threads."""

    async def go() -> tuple[int, int]:
        engine = Engine(replace(Settings(), blocking=blocking))
        await asyncio.gather(*(engine.prepare() for _ in range(requests)))
        return engine.meter.loop_units, engine.meter.worker_units

    return asyncio.run(go())


def bytes_streamed(cumulative: bool, tokens: int) -> int:
    """Send one answer through the real engine and count what it wrote."""

    async def go() -> int:
        cheap = Settings(step_units=0, request_units=0, prefill_units=0, prepare_units=0)
        engine = Engine(replace(cheap, cumulative=cumulative))
        await _drain(engine, tokens)
        return engine.meter.bytes_sent

    return asyncio.run(go())


def peak_memory(cumulative: bool, tokens: int) -> int:
    """Peak bytes when a slow reader leaves every event waiting. Measured, so it varies."""
    writer = Writer(cumulative)
    tracemalloc.start()
    waiting = [writer.event(f"word{n} ") for n in range(tokens)]
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return peak if waiting else 0


@dataclass
class Job:
    """Work in a thread. Python can't stop a thread from outside, so it has to look at a flag."""

    steps: int
    pause_at: int
    checks_flag: bool

    def __post_init__(self) -> None:
        self.done = 0
        self.stop = threading.Event()
        self.reached, self.resume = threading.Event(), threading.Event()

    def work(self) -> None:
        while self.done < self.steps:
            if self.checks_flag and self.stop.is_set():
                return
            self.done += 1
            if self.done == self.pause_at:  # hold still, so that every run cancels at this step
                self.reached.set()
                self.resume.wait()

    async def run(self) -> None:
        try:
            await asyncio.to_thread(self.work)
        except asyncio.CancelledError:
            self.stop.set()
            raise


def steps_after_cancel(checks_flag: bool, steps: int = 200, cancel_at: int = 5) -> tuple[bool, int]:
    """Cancel the task at a known step. Returns whether it reports cancelled, and steps it made."""

    async def go() -> tuple[bool, int]:
        job = Job(steps, cancel_at, checks_flag)
        task = asyncio.create_task(job.run())
        await asyncio.to_thread(job.reached.wait)
        task.cancel()
        await asyncio.wait([task])
        job.resume.set()
        await asyncio.get_running_loop().shutdown_default_executor()  # wait for the thread
        return task.cancelled(), job.done

    return asyncio.run(go())


def growth(count: Callable[[int], int], sizes: list[int]) -> list[float]:
    """How much the count grows each time the size doubles."""
    counts = [count(n) for n in sizes]
    return [b / a for a, b in pairwise(counts)]
