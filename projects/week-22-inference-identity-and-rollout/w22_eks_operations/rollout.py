"""Move traffic to a new version in steps, and stop at the first window that looks worse.

The traffic is simulated from version profiles. The controller only sees window metrics, so the
same decisions would work on numbers from a real monitoring system.
"""

import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Action = Literal["promote", "hold", "rollback"]
STEPS = (5, 25, 50, 100)
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class Profile(BaseModel):
    """How a version behaves. The controller never reads this, only its measurements."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    error_rate: float = Field(ge=0, le=1)
    median_ms: float = Field(gt=0)
    spread: float = Field(ge=0)
    gpu_memory: float = Field(ge=0, le=1)
    gpu_leak_per_window: float = Field(default=0, ge=0)
    failing_health_checks: bool = False


@dataclass(frozen=True)
class Window:
    requests: int
    errors: int
    p95_ms: float
    gpu_memory: float
    healthy: bool

    @property
    def error_rate(self) -> float:
        return self.errors / self.requests if self.requests else 0.0


@dataclass(frozen=True)
class Limits:
    min_requests: int = 200
    max_error_increase: float = 0.005
    max_z: float = 2.33  # about 1% false alarms per look if nothing changed
    max_p95_ratio: float = 1.25
    max_gpu_memory: float = 0.92


@dataclass(frozen=True)
class Record:
    percent: int
    window: Window
    action: Action
    reason: str


def observe(profile: Profile, requests: int, age: int, rng: random.Random) -> Window:
    """Simulate one window. `age` is how many windows this version has been running."""
    errors = sum(rng.random() < profile.error_rate for _ in range(requests))
    latencies = sorted(
        profile.median_ms * math.exp(rng.gauss(0, profile.spread)) for _ in range(requests)
    )
    p95 = latencies[math.ceil(0.95 * requests) - 1] if requests else 0.0
    memory = min(1.0, profile.gpu_memory + profile.gpu_leak_per_window * age)
    return Window(requests, errors, p95, memory, not profile.failing_health_checks)


def error_z(canary: Window, stable: Window) -> float:
    """How surprising the extra errors are, in standard errors. A two-proportion z score."""
    pooled = (canary.errors + stable.errors) / (canary.requests + stable.requests)
    spread = math.sqrt(pooled * (1 - pooled) * (1 / canary.requests + 1 / stable.requests))
    return (canary.error_rate - stable.error_rate) / spread if spread else 0.0


def judge(canary: Window, stable: Window, limits: Limits) -> tuple[Action, str]:
    # Health and memory need no statistics, so they are checked before the sample size.
    if not canary.healthy:
        return "rollback", "pods fail their health checks"
    if canary.gpu_memory > limits.max_gpu_memory:
        return "rollback", f"GPU memory {canary.gpu_memory:.0%} is over the limit"
    if min(canary.requests, stable.requests) < limits.min_requests:
        return "hold", f"only {canary.requests} canary requests"
    increase = canary.error_rate - stable.error_rate
    if increase > limits.max_error_increase and error_z(canary, stable) > limits.max_z:
        return "rollback", f"errors {canary.error_rate:.1%} against {stable.error_rate:.1%}"
    if canary.p95_ms > stable.p95_ms * limits.max_p95_ratio:
        return "rollback", f"p95 {canary.p95_ms:.0f} ms against {stable.p95_ms:.0f} ms"
    return "promote", "within limits"


def roll_out(
    candidate: Profile,
    stable: Profile,
    limits: Limits | None = None,
    requests_per_window: int = 8000,
    bake_windows: int = 2,
    max_holds: int = 3,
    seed: int = 22,
) -> list[Record]:
    """Each step must pass `bake_windows` windows. Too little evidence ends in a rollback."""
    limits = limits or Limits()
    rng = random.Random(seed)
    records: list[Record] = []
    age = holds = 0
    for percent in STEPS:
        passed = 0
        while passed < bake_windows:
            canary = observe(candidate, requests_per_window * percent // 100, age, rng)
            # At 100% there is no live stable traffic, so compare with a full earlier window.
            baseline = requests_per_window * (100 - percent) // 100 or requests_per_window
            action, reason = judge(canary, observe(stable, baseline, 0, rng), limits)
            age += 1
            if action == "hold":
                holds += 1
                if holds > max_holds:
                    action, reason = "rollback", f"still too little evidence: {reason}"
            records.append(Record(percent, canary, action, reason))
            if action == "rollback":
                return records
            passed += action == "promote"
    return records


def load_profiles(path: Path = FIXTURES / "versions.json") -> dict[str, Profile]:
    profiles = TypeAdapter(list[Profile]).validate_json(path.read_text())
    return {profile.version: profile for profile in profiles}
