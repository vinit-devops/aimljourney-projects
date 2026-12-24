"""The scaling rule of the Kubernetes Horizontal Pod Autoscaler, with a choice of signals."""

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Literal

Signal = Literal["cpu", "queue", "tokens"]
TOLERANCE = 0.1  # ignore deviations of up to 10%, as Kubernetes does by default


@dataclass(frozen=True)
class Load:
    """What a metrics system would report at one moment, summed over all ready replicas."""

    ready: int
    cpu: float  # 1.0 for each fully used host processor
    waiting: int
    tokens: float  # running and waiting


@dataclass
class Scaler:
    signal: Signal
    target: float  # per replica
    minimum: int
    maximum: int
    hold_down_seconds: float = 300
    _wishes: deque[tuple[float, int]] = field(default_factory=deque)

    def __post_init__(self) -> None:
        if self.target <= 0:
            raise ValueError("the target must be above zero")
        if not 1 <= self.minimum <= self.maximum:
            raise ValueError("need 1 <= minimum <= maximum")

    def desired(self, now: float, current: int, load: Load) -> int:
        """`current` includes replicas that are still starting, so nothing is ordered twice."""
        total = {"cpu": load.cpu, "queue": load.waiting, "tokens": load.tokens}[self.signal]
        ratio = total / (self.target * max(current, 1))
        wish = current if abs(ratio - 1) <= TOLERANCE else math.ceil(total / self.target)
        wish = min(max(wish, self.minimum), self.maximum)
        # Going down waits until no recent moment asked for more. Going up does not wait.
        self._wishes.append((now, wish))
        while self._wishes[0][0] < now - self.hold_down_seconds:
            self._wishes.popleft()
        return wish if wish >= current else min(current, max(w for _, w in self._wishes))


def make_scaler(
    signal: Signal, tokens_per_replica: float, minimum: int, maximum: int, target: float | None
) -> Scaler:
    defaults = {"cpu": 0.7, "queue": 4.0, "tokens": 0.6 * tokens_per_replica}
    return Scaler(signal, defaults[signal] if target is None else target, minimum, maximum)
