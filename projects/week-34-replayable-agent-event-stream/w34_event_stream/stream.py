"""Join the stored log to live events, one bounded queue per connected reader."""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from .schema import TERMINAL, Event, Json, for_client
from .store import Store


@dataclass(eq=False)
class Subscription:
    queue: asyncio.Queue[Event]
    lagged: bool = False


@dataclass
class Broker:
    """Fan-out inside one process. Several processes would need Redis or LISTEN/NOTIFY here."""

    queue_size: int = 64
    readers: dict[str, set[Subscription]] = field(default_factory=dict)

    def subscribe(self, run_id: str) -> Subscription:
        subscription = Subscription(asyncio.Queue(self.queue_size))
        self.readers.setdefault(run_id, set()).add(subscription)
        return subscription

    def unsubscribe(self, run_id: str, subscription: Subscription) -> None:
        readers = self.readers.get(run_id, set())
        readers.discard(subscription)
        if not readers:
            self.readers.pop(run_id, None)

    def publish(self, event: Event) -> None:
        for reader in self.readers.get(event.run_id, set()):
            if reader.lagged:
                continue  # Adding anything after a dropped event would hide the gap.
            try:
                reader.queue.put_nowait(event)
            except asyncio.QueueFull:
                reader.lagged = True


def frame(kind: str, data: Json, event_id: int | None = None) -> str:
    # json.dumps escapes newlines, so the payload can't break out of its `data:` line.
    head = "" if event_id is None else f"id: {event_id}\n"
    return f"{head}event: {kind}\ndata: {json.dumps(data, sort_keys=True)}\n\n"


def event_frame(event: Event, client_version: int) -> str:
    version, payload = for_client(event, client_version)
    return frame(event.kind, {"version": version, "at": event.at, "data": payload}, event.seq)


async def stream(
    store: Store,
    broker: Broker,
    run_id: str,
    user: str,
    after: int,
    heartbeat: float,
    client_version: int = 2,
) -> AsyncIterator[str]:
    """Yield SSE frames after event `after` until the run ends or the reader must go."""
    # Subscribe before reading the log. The other order loses what arrives in between.
    subscription = broker.subscribe(run_id)
    try:
        run = store.run(run_id)
        if not run.trimmed_to <= after <= run.last_seq:
            # We can't fill this gap, so send the full state and the number it belongs to.
            yield frame("stream.reset", run.snapshot(), run.last_seq)
            if run.finished:
                return
            after = run.last_seq
        sent = after
        while batch := store.events(run_id, sent):
            for event in batch:
                yield event_frame(event, client_version)
                sent = event.seq
                if event.kind in TERMINAL:
                    return
        while True:
            if subscription.lagged and subscription.queue.empty():
                yield frame("stream.lagged", {"resume_after": sent})
                return
            event = None
            try:
                event = await asyncio.wait_for(subscription.queue.get(), heartbeat)
            except TimeoutError:
                pass
            # A stream can outlive a permission, so ask again before sending anything.
            if not store.may_read(run_id, user):
                store.audit(user, "stream.read", run_id, "revoked", {"after": sent})
                yield frame("stream.closed", {"reason": "access revoked"})
                return
            if event is None:
                yield ": keep-alive\n\n"
            elif event.seq > sent:  # The replay may already have sent it.
                yield event_frame(event, client_version)
                sent = event.seq
                if event.kind in TERMINAL:
                    return
    finally:
        broker.unsubscribe(run_id, subscription)
