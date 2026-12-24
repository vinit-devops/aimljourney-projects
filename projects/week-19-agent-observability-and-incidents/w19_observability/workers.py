"""One trace through an async web process, a real queue and separate worker processes."""

import asyncio
import multiprocessing as mp
import os
from multiprocessing.queues import Queue

from .tracing import Headers, Span, Tracer, extract, inject, tenant

Job = tuple[str, Headers]


def worker(jobs: "Queue[Job | None]", results: "Queue[tuple[int, list[Span]]]") -> None:
    """Runs in its own process. It knows nothing but the text that came with the job."""
    while (job := jobs.get()) is not None:
        ticket, headers = job
        spans: list[Span] = []
        tracer = Tracer(spans.append)
        parent, owner = extract(headers)
        with tenant(owner), tracer.span(f"process {ticket}", parent, process__role="worker"):
            with tracer.span("chat answer", process__role="worker"):
                pass
        results.put((os.getpid(), spans))


async def handle(
    ticket: str, owner: str, tracer: Tracer, jobs: "Queue[Job | None]", keep_headers: bool
) -> None:
    with tenant(owner), tracer.span(f"ticket {ticket}", process__role="web"):

        async def step(name: str) -> None:
            with tracer.span(name, process__role="web"):
                await asyncio.sleep(0)  # give other tickets a chance to get in between

        await asyncio.gather(step("chat plan"), step("search help pages"))
        with tracer.span("send to queue", process__role="web"):
            jobs.put((ticket, inject() if keep_headers else {}))


def run_tickets(tickets: dict[str, str], keep_headers: bool = True) -> tuple[list[Span], set[int]]:
    """Handle all tickets at once and return every span with the IDs of the worker processes."""
    context = mp.get_context("spawn")  # a fresh interpreter: nothing is inherited by accident
    jobs: Queue[Job | None] = context.Queue()
    results: Queue[tuple[int, list[Span]]] = context.Queue()
    processes = [context.Process(target=worker, args=(jobs, results)) for _ in range(2)]
    for process in processes:
        process.start()
    spans: list[Span] = []
    pids: set[int] = set()
    try:
        tracer = Tracer(spans.append)

        async def web() -> None:
            work = [handle(t, owner, tracer, jobs, keep_headers) for t, owner in tickets.items()]
            await asyncio.gather(*work)

        asyncio.run(web())
        for _ in tickets:
            pid, received = results.get(timeout=30)
            pids.add(pid)
            spans += received
        for _ in processes:
            jobs.put(None)
        for process in processes:
            process.join(timeout=10)
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
    return spans, pids


def tree(spans: list[Span]) -> list[str]:
    """Draw each trace as an indented tree. A span whose parent is unknown becomes a root."""
    known = {s.span_id for s in spans}

    def draw(span: Span, depth: int) -> list[str]:
        a = span.attributes
        role, owner = a.get("process.role", "?"), a.get("tenant.id", "tenant unknown")
        lines = [f"{'  ' * depth}{span.name}  [{role}, {owner}]"]
        children = [s for s in spans if s.parent_id == span.span_id]
        for child in sorted(children, key=lambda s: s.name):
            lines += draw(child, depth + 1)
        return lines

    roots = sorted((s for s in spans if s.parent_id not in known), key=lambda s: s.name)
    return [line for root in roots for line in draw(root, 0)]
