"""A simulated downstream service: a few workers, a queue, and faults that start and stop."""

import asyncio
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .protections import Unavailable, WaitingLine
from .virtual import now

FaultKind = Literal["slow", "error", "hang", "garbage", "poison", "mixup"]


@dataclass(frozen=True)
class Fault:
    target: str
    kind: FaultKind
    start: float = 30.0
    end: float = 50.0
    factor: float = 6.0  # how much slower, for "slow"


@dataclass
class Job:
    tenant: str
    work: Callable[[FaultKind | None], object]
    reply: asyncio.Future[object]
    expires: float


class Dependency:
    """Work goes on after a caller gives up, unless the caller's deadline travels with it."""

    def __init__(
        self,
        name: str,
        workers: int,
        seconds: float,
        line: WaitingLine[Job],
        rng: random.Random,
        faults: tuple[Fault, ...] = (),
        honour_deadlines: bool = False,
    ) -> None:
        self.name, self.seconds, self.line, self.rng = name, seconds, line, rng
        self.faults = [f for f in faults if f.target == name]
        self.honour_deadlines = honour_deadlines
        self.calls = self.wasted = 0
        self.tasks = [asyncio.create_task(self._work()) for _ in range(workers)]

    async def call(
        self, tenant: str, work: Callable[[FaultKind | None], object], patience: float
    ) -> object:
        self.calls += 1
        reply: asyncio.Future[object] = asyncio.get_running_loop().create_future()
        self.line.put(tenant, Job(tenant, work, reply, now() + patience))
        try:
            return await asyncio.wait_for(reply, patience)
        except TimeoutError as exc:
            raise Unavailable(f"{self.name} timed out") from exc

    def _fault(self) -> Fault | None:
        return next((f for f in self.faults if f.start <= now() < f.end), None)

    async def _work(self) -> None:
        while True:
            job = await self.line.get()
            if self.honour_deadlines and now() >= job.expires:
                continue  # nobody is waiting any more, so don't spend a worker on it
            fault = self._fault()
            kind = fault.kind if fault else None
            seconds = self.seconds * self.rng.uniform(0.7, 1.3)
            if fault and kind == "slow":
                seconds *= fault.factor
            if fault and kind == "hang":
                seconds = max(seconds, fault.end - now())
            await asyncio.sleep(seconds)
            if job.reply.done():
                self.wasted += 1
            elif kind == "error":
                job.reply.set_exception(Unavailable(f"{self.name} failed"))
            else:
                job.reply.set_result(job.work(kind))
