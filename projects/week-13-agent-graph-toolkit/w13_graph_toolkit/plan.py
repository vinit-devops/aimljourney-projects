"""The plan: a directed graph where an edge means "must finish before"."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class PlanError(ValueError):
    """The plan cannot be built or run. The message says which task to look at."""


@dataclass
class Steps:
    """Counts tasks and edges looked at. Unlike a timer, it gives the same answer every run."""

    count: int = 0

    def add(self, amount: int = 1) -> None:
        self.count += amount


@dataclass(frozen=True)
class Plan:
    """Adjacency lists in both directions. Looking up a task's neighbours never scans the plan."""

    minutes: Mapping[str, int]
    needs: Mapping[str, tuple[str, ...]]
    unlocks: Mapping[str, tuple[str, ...]]

    @property
    def size(self) -> int:
        """Tasks plus edges, the V + E in the complexity table."""
        return len(self.minutes) + sum(map(len, self.needs.values()))

    def require(self, name: str) -> str:
        if name not in self.minutes:
            raise PlanError(f"no task named {name!r}")
        return name


@dataclass
class PlanBuilder:
    """Collects tasks in any order, then checks the whole plan once.

    A builder earns its place here because a task may name one that has not been added yet.
    Cycles are allowed: explaining them is a job for `order.py`.
    """

    _minutes: dict[str, int] = field(default_factory=dict)
    _needs: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def task(self, name: str, minutes: int = 1, needs: Iterable[str] = ()) -> Self:
        if name in self._minutes:
            raise PlanError(f"task {name!r} is defined twice")
        if minutes < 1:
            raise PlanError(f"task {name!r} needs a duration of at least one minute")
        self._minutes[name] = minutes
        self._needs[name] = tuple(dict.fromkeys(needs))  # Drops repeats and keeps the order.
        return self

    def build(self) -> Plan:
        unlocks: dict[str, list[str]] = {name: [] for name in self._minutes}
        for name, needs in self._needs.items():
            for need in needs:
                if need not in unlocks:
                    raise PlanError(f"task {name!r} needs unknown task {need!r}")
                unlocks[need].append(name)
        return Plan(
            dict(self._minutes), dict(self._needs), {k: tuple(v) for k, v in unlocks.items()}
        )


def load_plan(path: Path = FIXTURES / "plan.json") -> Plan:
    builder = PlanBuilder()
    try:
        for row in json.loads(path.read_text())["tasks"]:
            builder.task(row["name"], row["minutes"], row["needs"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise PlanError(f"{path.name} is not a valid plan file") from exc
    return builder.build()
