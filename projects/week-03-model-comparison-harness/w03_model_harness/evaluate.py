"""Score every configuration on the same tickets and compare them pair by pair."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import numpy as np

from .contracts import Ticket
from .runner import Outcome

Run = Callable[[Ticket], Awaitable[Outcome]]


@dataclass(frozen=True)
class Scored:
    ticket: Ticket
    outcome: Outcome

    @property
    def correct(self) -> bool:
        """All three fields. A ticket sent to the wrong team is not two thirds useful."""
        return self.outcome.answer == self.ticket.expected

    @property
    def wrong_fields(self) -> list[str]:
        if self.outcome.answer is None:
            return [str(self.outcome.error)]
        got, want = self.outcome.answer.model_dump(), self.ticket.expected.model_dump()
        return [f"{k}: {got[k]} (expected {want[k]})" for k in want if got[k] != want[k]]


@dataclass(frozen=True)
class Interval:
    mean: float
    low: float
    high: float

    @property
    def clear(self) -> bool:
        return self.low > 0 or self.high < 0


async def evaluate(tickets: Sequence[Ticket], run: Run) -> list[Scored]:
    return [Scored(t, await run(t)) for t in tickets]


def paired_bootstrap(
    a: Sequence[float], b: Sequence[float], samples: int = 4000, seed: int = 11
) -> Interval:
    """95% interval for the mean of b minus a, resampling whole cases.

    Each case keeps its own pair, so a hard ticket that slows both models cancels out.
    """
    if len(a) != len(b) or not a:
        raise ValueError("both runs must score the same, non-empty list of cases")
    difference = np.asarray(b, dtype=float) - np.asarray(a, dtype=float)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(difference), (samples, len(difference)))
    low, high = np.percentile(difference[picks].mean(axis=1), [2.5, 97.5])
    return Interval(float(difference.mean()), float(low), float(high))


def compare(a: list[Scored], b: list[Scored]) -> dict[str, Interval]:
    if [s.ticket.id for s in a] != [s.ticket.id for s in b]:
        raise ValueError("runs are not paired: they cover different tickets")
    return {
        "correct": paired_bootstrap([s.correct for s in a], [s.correct for s in b]),
        "seconds": paired_bootstrap([s.outcome.seconds for s in a], [s.outcome.seconds for s in b]),
        "usd": paired_bootstrap([s.outcome.usd for s in a], [s.outcome.usd for s in b]),
    }
