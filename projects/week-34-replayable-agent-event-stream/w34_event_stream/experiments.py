"""Break the stream on purpose and count what the reader ends up with."""

import asyncio
from dataclasses import dataclass

from .app import Service, create_app
from .client import AsgiStream, Transcript, follow
from .schema import RunFinished, RunStarted, StepStarted
from .store import Store
from .stream import Broker


def fixed_clock() -> str:
    return "2030-01-07T09:00:00+00:00"


def new_run(queue_size: int = 64) -> Service:
    service = Service(Store(":memory:", fixed_clock), Broker(queue_size))
    service.store.create_run("run-1", "amina")
    return service


def write(service: Service, count: int) -> None:
    for number in range(count):
        event = StepStarted(step=number + 1, name="work")
        service.broker.publish(service.store.append("run-1", "step.started", event))


@dataclass(frozen=True)
class Seam:
    order: str
    expected: int
    ids: list[int]

    @property
    def lost(self) -> int:
        return self.expected - len(set(self.ids))

    @property
    def repeated(self) -> int:
        return len(self.ids) - len(set(self.ids))


async def seam(burst: int, stored: int = 10) -> list[Seam]:
    """Let `burst` events land at the worst moment: while a reader is joining."""
    results = []
    for order in ("read, then subscribe", "subscribe, then read", "same, skip seen ids"):
        service = new_run(queue_size=burst + 1)
        write(service, stored)
        subscribe_first = order != "read, then subscribe"
        if subscribe_first:
            subscription = service.broker.subscribe("run-1")
            write(service, burst)
            replayed = service.store.events("run-1", 0, stored + burst)
        else:
            replayed = service.store.events("run-1", 0, stored + burst)
            write(service, burst)
            subscription = service.broker.subscribe("run-1")
        write(service, 1)  # One ordinary live event, to show the stream carries on.
        ids = [event.seq for event in replayed]
        while not subscription.queue.empty():
            seq = subscription.queue.get_nowait().seq
            if order != "same, skip seen ids" or seq > ids[-1]:
                ids.append(seq)
        results.append(Seam(order, stored + burst + 1, ids))
        service.store.close()
    return results


async def flaky(events: int, drop_every: int, queue_size: int = 64) -> Transcript:
    """Follow a busy run over a connection that breaks after every `drop_every` events."""
    service = new_run(queue_size)
    service.heartbeat = 0.05
    app = create_app(service)

    async def produce() -> None:
        for number in range(events - 1):
            write(service, 1)
            # An uneven pace: the reader is sometimes behind, sometimes waiting for live events.
            for _ in range(number * 7 % 23):
                await asyncio.sleep(0)
        end = service.store.append("run-1", "run.finished", RunFinished(summary="done"))
        service.broker.publish(end)

    producer = asyncio.create_task(produce())
    result = await asyncio.wait_for(follow(app, "run-1", "demo-amina", drop_every), 60)
    await producer
    return result


@dataclass(frozen=True)
class Slow:
    burst: int
    queue_size: int
    before_cut: int
    lagged: int
    after: Transcript


async def slow_reader(burst: int, queue_size: int) -> Slow:
    """Stall one reader while `burst` events arrive, then let it read and reconnect."""
    service = new_run(queue_size)
    app = create_app(service)
    service.broker.publish(service.store.append("run-1", "run.started", RunStarted(goal="burst")))
    ids, lagged = [], 0
    async with AsgiStream(
        app, "/runs/run-1/events", {"Authorization": "Bearer demo-amina"}
    ) as response:
        frames = response.frames()
        ids.append((await anext(frames)).id)
        await asyncio.sleep(0.01)  # Let the server finish the replay and wait for live events.
        write(service, burst)
        end = service.store.append("run-1", "run.finished", RunFinished(summary="done"))
        service.broker.publish(end)
        async for item in frames:
            lagged += item.event == "stream.lagged"
            if item.id is not None:
                ids.append(item.id)
    before = len(ids)
    if lagged:
        headers = {"Authorization": "Bearer demo-amina", "Last-Event-ID": str(ids[-1])}
        async with AsgiStream(app, "/runs/run-1/events", headers) as response:
            ids += [item.id async for item in response.frames() if item.id is not None]
    return Slow(burst, queue_size, before, lagged, Transcript(ids=ids, connections=1 + lagged))
