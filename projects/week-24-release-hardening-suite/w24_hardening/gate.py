"""Run every suite against a candidate and decide. All reasons are reported, not only the first."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .load import Latency, simulate_load
from .quality import Comparison, compare, run_cases
from .recovery import Drill, drill
from .security import run_attacks
from .service import FIXTURES, Release, start


@dataclass(frozen=True)
class Limits:
    min_quality: float = 0.70
    alpha: float = 0.05
    max_p95_ms: float = 25.0
    requests_per_second: float = 100.0
    max_rpo_minutes: int = 15
    max_rto_minutes: int = 10


class Day(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    requests: int = Field(gt=0)
    failed: int = Field(ge=0)


@dataclass(frozen=True)
class Budget:
    """An availability target allows some failures. This is how much of that is left."""

    target: float
    allowed: float
    used: int

    @property
    def left(self) -> float:
        return 1 - self.used / self.allowed

    def blocks(self, release: Release) -> str | None:
        # A frozen service may still ship the change that makes it reliable again.
        if self.left <= 0 and release.kind != "reliability":
            return "error budget is spent, only reliability work may ship"
        return None


def load_days(path: Path = FIXTURES / "availability.json") -> list[Day]:
    return TypeAdapter(list[Day]).validate_json(path.read_text())


def budget(days: list[Day], target: float = 0.995, extra_failures: int = 0) -> Budget:
    if not 0 < target < 1:
        raise ValueError("the target must lie between 0 and 1")
    allowed = sum(d.requests for d in days) * (1 - target)
    return Budget(target, allowed, sum(d.failed for d in days) + extra_failures)


@dataclass(frozen=True)
class Verdict:
    release: Release
    quality: Comparison
    attacks: dict[str, bool]
    latency: Latency
    recovery: Drill
    reasons: tuple[tuple[str, str], ...]
    warnings: tuple[str, ...]

    @property
    def shipped(self) -> bool:
        return not self.reasons


def _p(value: float) -> str:
    return "p < 0.001" if value < 0.001 else f"p = {value:.3f}"


def check(
    candidate: Release, current: Release, remaining: Budget, limits: Limits | None = None
) -> Verdict:
    limits = limits or Limits()
    quality = compare(run_cases(start(current)), run_cases(start(candidate)))
    attacks = run_attacks(lambda: start(candidate))
    latency = simulate_load(start(candidate), limits.requests_per_second)
    recovery = drill(candidate)
    reasons: list[tuple[str, str]] = []
    warnings: list[str] = []
    if quality.after < limits.min_quality:
        reasons.append(
            ("quality", f"{quality.after:.0%} right, the floor is {limits.min_quality:.0%}")
        )
    if quality.after < quality.before:
        detail = f"broke {quality.broken}, fixed {quality.fixed}, {_p(quality.p_worse)}"
        if quality.p_worse < limits.alpha:
            reasons.append(("quality", detail))
        else:
            warnings.append(f"quality fell, but it could be chance: {detail}")
    # No averages here. One attack that gets through is enough.
    if failed := [name for name, held in attacks.items() if not held]:
        reasons.append(("security", f"{len(failed)} attack(s) worked, first: {failed[0]}"))
    if latency.p95_ms > limits.max_p95_ms:
        reasons.append(("load", f"p95 {latency.p95_ms:.0f} ms, limit {limits.max_p95_ms:.0f} ms"))
    reasons += [("recovery", problem) for problem in recovery.problems]
    if recovery.rpo_minutes > limits.max_rpo_minutes:
        reasons.append(("recovery", f"would lose {recovery.rpo_minutes} minutes of writes"))
    if recovery.rto_minutes > limits.max_rto_minutes:
        reasons.append(("recovery", f"restore takes {recovery.rto_minutes} minutes"))
    if blocked := remaining.blocks(candidate):
        reasons.append(("budget", blocked))
    return Verdict(candidate, quality, attacks, latency, recovery, tuple(reasons), tuple(warnings))
