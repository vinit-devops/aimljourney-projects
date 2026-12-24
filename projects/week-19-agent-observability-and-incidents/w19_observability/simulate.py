"""A simulated support agent: arrivals, a queue, workers and four faults.

Time is virtual and every number is invented. The spans, however, go through the real tracer,
and the monitoring in `detect.py` sees only what a real system would send it.
"""

import random
from collections import deque
from dataclasses import dataclass, field

from .tracing import Span, Tracer, Value, tenant

TENANTS = {"acme": 0.5, "globex": 0.3, "initech": 0.2}
FAULTS = {  # minute at which each one starts
    "slow model": 20,
    "broken tool": 60,
    "bad prompt": 100,
    "endless loop": 140,
}
FIXES = {
    "slow model": "switch to the fallback model",
    "broken tool": "roll the order tool back",
    "bad prompt": "return to prompt v7",
    "endless loop": "cap model calls at 3 per run",
}
SPEEDS = {"large": 6.0, "fallback": 6.5}


@dataclass
class World:
    """The running system. Faults and fixes change its settings, never its telemetry."""

    seed: int = 19
    workers: int = 5
    per_minute: float = 6.0
    faults: dict[str, int] = field(default_factory=lambda: dict(FAULTS))
    fixed: set[str] = field(default_factory=set)
    spans: list[Span] = field(default_factory=list)
    queue: deque[tuple[float, str]] = field(default_factory=deque)
    ages: list[float] = field(default_factory=list)  # oldest waiting job, once a minute
    now: float = 0.0

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.tracer = Tracer(self.spans.append, ids=random.Random(self.seed + 1))
        self._free_at = [0.0] * self.workers
        self._next_arrival = 0.0

    def started(self, fault: str) -> bool:
        return fault in self.faults and self.now >= self.faults[fault] * 60

    def broken(self, fault: str) -> bool:
        return self.started(fault) and fault not in self.fixed

    @property
    def oldest(self) -> float:
        """Age of the job at the front. Length alone doesn't tell how long people wait."""
        return self.now - self.queue[0][0] if self.queue else 0.0

    def minute(self) -> None:
        for _ in range(60):
            while self._next_arrival <= self.now:
                owner = self.rng.choices(list(TENANTS), list(TENANTS.values()))[0]
                self.queue.append((self._next_arrival, owner))
                self._next_arrival += self.rng.expovariate(self.per_minute / 60)
            for n, free in enumerate(self._free_at):
                if self.queue and free <= self.now:
                    arrived, owner = self.queue.popleft()
                    self._free_at[n] = self._run(arrived, owner)
            self.now += 1
        self.ages.append(self.oldest)

    def finished(self, name: str, since: float = 0.0) -> list[Span]:
        """Spans that have ended by now. A run in progress is invisible, as in real life."""
        return [s for s in self.spans if s.name == name and since <= s.end <= self.now]

    def _run(self, arrived: float, owner: str) -> float:
        """Work through one ticket and return when the worker is free again."""
        rng, start = self.rng, self.now
        model = "fallback" if "slow model" in self.fixed else "large"
        prompt = "v8" if self.broken("bad prompt") else "v7"
        children: list[tuple[str, float, float, dict[str, Value], str]] = []
        clock = start

        def chat(turn: int) -> None:
            nonlocal clock
            seconds = SPEEDS[model] * rng.uniform(0.7, 1.3)
            seconds *= 6 if model == "large" and self.broken("slow model") else 1
            usage: dict[str, Value] = {
                "gen_ai.operation.name": "chat",
                "gen_ai.request.model": model,
                "gen_ai.usage.input_tokens": 900 + 700 * turn,
                "gen_ai.usage.output_tokens": rng.randrange(100, 200),
                "gen_ai.input.messages": f"I'm ana{rng.randrange(99)}@example.com, where is it?",
            }
            children.append(("chat", clock, clock + seconds, usage, ""))
            clock += seconds

        chat(0)
        failed = True
        for _ in range(3):  # the tool gets two retries
            failed = rng.random() < (0.85 if self.broken("broken tool") else 0.01)
            name: dict[str, Value] = {"gen_ai.tool.name": "order_lookup"}
            children.append(("tool", clock, clock + 1, name, "ToolTimeout" if failed else ""))
            clock += 1
            if not failed:
                break
        calls = 2
        if owner == "globex" and self.started("endless loop"):
            # The cap limits the damage. Whatever makes the agent loop is still there.
            calls = 3 if "endless loop" in self.fixed else 12
        for turn in range(1, calls):
            chat(turn)
        bad = failed or rng.random() < (0.5 if prompt == "v8" else 0.04)
        with tenant(owner):
            run = self.tracer.record(
                "run",
                arrived,
                clock,
                attributes={
                    "gen_ai.prompt.version": prompt,
                    "queue.wait_s": round(start - arrived, 1),
                    # Did the customer get help? In reality this signal arrives later.
                    "run.outcome": "bad" if bad else "good",
                    "enduser.id": f"customer-{rng.randrange(500)}",
                },
            )
            for name_, begin, end, attributes, error in children:
                self.tracer.record(name_, begin, end, run.link, attributes, error)
        return clock
