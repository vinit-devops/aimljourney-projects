"""Experiments: steady traffic, one fault, and a task-level measure of what users got."""

import asyncio
import random
from dataclasses import dataclass, field

from .assistant import PATIENCE, PROTECTED, RETURN_DAYS, Answer, Assistant, Policy, Task
from .dependency import Dependency, Fault, Job
from .protections import Fifo, WeightedFair
from .virtual import now, run_virtual

RATES = {"big": 4.0, "quiet-a": 1.0, "quiet-b": 1.0}  # tasks per second
SERVICES = {"search": (10, 0.2), "tool": (10, 0.3), "model": (12, 1.0)}  # workers, seconds
SECONDS = 120.0
TARGET = 0.95  # of tasks: correct, for the right tenant, before the person gives up


@dataclass(frozen=True)
class Burst:
    tenant: str = "big"
    factor: float = 5.0
    start: float = 30.0
    end: float = 60.0


@dataclass(frozen=True)
class Experiment:
    name: str
    hypothesis: str
    faults: tuple[Fault, ...] = ()
    burst: Burst | None = None

    @property
    def end(self) -> float:
        return max([f.end for f in self.faults] + [self.burst.end if self.burst else 0.0])


EXPERIMENTS = {
    e.name: e
    for e in (
        Experiment("calm", "without a fault, both versions meet the target"),
        Experiment(
            "slow-model",
            "a short slowdown ends when the cause ends",
            (Fault("model", "slow"),),
        ),
        Experiment(
            "search-down",
            "known passages carry policy questions through",
            (Fault("search", "error"),),
        ),
        Experiment(
            "broken-tool",
            "order questions go to a person, never to a guess",
            (Fault("tool", "garbage"),),
        ),
        Experiment(
            "poisoned-index",
            "edited passages never reach the model",
            (Fault("search", "poison"),),
        ),
        Experiment(
            "index-mixup",
            "another tenant's passage is never shown",
            (Fault("search", "mixup"),),
        ),
        Experiment("tenant-burst", "one tenant's import doesn't slow the others", burst=Burst()),
    )
}


@dataclass(frozen=True)
class Result:
    task: Task
    answer: Answer
    seconds: float

    @property
    def verdict(self) -> str:
        """Judged from outside, as a user would. HTTP status plays no part in it."""
        if self.answer.rung == "handoff" and self.seconds <= PATIENCE:
            return "handoff"
        if self.answer.rung == "failed" or self.seconds > PATIENCE:
            return "failed"
        return "good" if self.task.truth in self.answer.text else "wrong"

    @property
    def leaked(self) -> bool:
        others = [t for t in RETURN_DAYS if t != self.task.tenant]
        return any(f"{RETURN_DAYS[t]} days" in self.answer.text for t in others) or any(
            f"parcel {t}-" in self.answer.text for t in others
        )


@dataclass
class Report:
    results: list[Result]
    calls: dict[str, int]
    wasted: dict[str, int] = field(default_factory=dict)

    def select(
        self, start: float = 0, end: float = SECONDS, tenant: str | None = None
    ) -> list[Result]:
        return [
            r
            for r in self.results
            if start <= r.task.arrived < end and tenant in (None, r.task.tenant)
        ]

    def share(
        self, verdict: str, start: float = 0, end: float = SECONDS, tenant: str | None = None
    ) -> float:
        chosen = self.select(start, end, tenant)
        return sum(r.verdict == verdict for r in chosen) / max(1, len(chosen))

    @property
    def leaks(self) -> int:
        return sum(r.leaked for r in self.results)

    def timeline(self, width: float = 10) -> list[float]:
        steps = int(SECONDS / width)
        return [self.share("good", n * width, (n + 1) * width) for n in range(steps)]

    def recovery(self, end: float, width: float = 5, level: float = 0.9) -> float | None:
        """Seconds after `end` until every later window is good again. None means never."""
        after = None
        for n in reversed(range(int((SECONDS - end) / width))):
            if self.share("good", end + n * width, end + (n + 1) * width) < level:
                break
            after = n * width
        return after

    def burn_rate(self, start: float = 0, end: float = SECONDS) -> float:
        """How many times faster than planned the error budget is being used."""
        return (1 - self.share("good", start, end)) / (1 - TARGET)


def arrivals(experiment: Experiment, rng: random.Random) -> list[Task]:
    """Open loop: people keep coming whether or not we are coping."""
    moments: list[tuple[float, str]] = []
    for tenant, rate in RATES.items():
        at = 0.0
        while at < SECONDS:
            burst = experiment.burst
            busy = burst and burst.tenant == tenant and burst.start <= at < burst.end
            at += rng.expovariate(rate * (burst.factor if burst and busy else 1))
            moments.append((at, tenant))
    moments = sorted(m for m in moments if m[0] < SECONDS)
    return [
        Task(n, tenant, rng.choice(("policy", "order")), at)
        for n, (at, tenant) in enumerate(moments)
    ]


async def _run(experiment: Experiment, policy: Policy, seed: int) -> Report:
    # Separate streams: a policy that retries more must not change who arrives when.
    traffic, service, client = (random.Random(f"{seed}-{s}") for s in ("in", "service", "client"))
    services = {}
    for name, (workers, seconds) in SERVICES.items():
        line: Fifo[Job] | WeightedFair[Job] = WeightedFair() if policy.fair else Fifo()
        services[name] = Dependency(
            name, workers, seconds, line, service, experiment.faults, policy.deadlines
        )
    assistant, results = Assistant(services, policy, client), []

    async def one(task: Task) -> None:
        await asyncio.sleep(task.arrived - now())
        answer = await assistant.answer(task)
        results.append(Result(task, answer, now() - task.arrived))

    await asyncio.gather(*(one(task) for task in arrivals(experiment, traffic)))
    for service_ in services.values():
        for worker in service_.tasks:
            worker.cancel()
    results.sort(key=lambda r: r.task.number)
    return Report(
        results,
        {name: s.calls for name, s in services.items()},
        {name: s.wasted for name, s in services.items()},
    )


def run(experiment: Experiment, policy: Policy = PROTECTED, seed: int = 32) -> Report:
    return run_virtual(_run(experiment, policy, seed))
