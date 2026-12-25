"""Event payloads, their versions, and the code that keeps old readers and old rows working."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

Json = dict[str, Any]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunStarted(Payload):
    goal: str


class StepStarted(Payload):
    step: int
    name: str


class StepFinishedV1(Payload):
    step: int
    text: str


class StepFinished(Payload):
    step: int
    name: str
    summary: str
    tokens: int | None = None


class RunFinished(Payload):
    summary: str


class RunFailed(Payload):
    reason: str


# The version written today for each kind. Rows on disk may be older.
CURRENT: dict[str, tuple[int, type[Payload]]] = {
    "run.started": (1, RunStarted),
    "step.started": (1, StepStarted),
    "step.finished": (2, StepFinished),
    "run.finished": (1, RunFinished),
    "run.failed": (1, RunFailed),
}
TERMINAL = frozenset({"run.finished", "run.failed"})


@dataclass(frozen=True)
class Event:
    run_id: str
    seq: int
    kind: str
    version: int
    payload: Json
    at: str


def _step_finished_1_to_2(old: Json) -> Json:
    # The name was never recorded in version 1. Say so instead of guessing one.
    return {"step": old["step"], "name": "unknown", "summary": old["text"], "tokens": None}


def _step_finished_2_to_1(new: Json) -> Json:
    return {"step": new["step"], "text": new["summary"]}


UPCASTERS: dict[tuple[str, int], Callable[[Json], Json]] = {
    ("step.finished", 1): _step_finished_1_to_2
}
DOWNCASTERS: dict[tuple[str, int], Callable[[Json], Json]] = {
    ("step.finished", 2): _step_finished_2_to_1
}


def upcast(kind: str, version: int, payload: Json) -> tuple[int, Json]:
    """Bring a stored payload to the current version, one step at a time."""
    if kind not in CURRENT:
        raise ValueError(f"unknown event kind: {kind}")
    target, model = CURRENT[kind]
    if version > target:
        raise ValueError(f"{kind} version {version} is newer than this server understands")
    while version < target:
        payload = UPCASTERS[kind, version](payload)
        version += 1
    return version, model.model_validate(payload).model_dump()


def for_client(event: Event, client_version: int) -> tuple[int, Json]:
    """Send a payload in the version the client asked for, or the oldest we can produce."""
    version, payload = event.version, event.payload
    while version > client_version and (event.kind, version) in DOWNCASTERS:
        payload = DOWNCASTERS[event.kind, version](payload)
        version -= 1
    return version, payload


def breaking_changes(old: type[Payload], new: type[Payload]) -> list[str]:
    """What a reader written for `old` would trip over in `new`. Added fields are safe."""
    before, after = old.model_json_schema(), new.model_json_schema()
    problems = []
    for name, field in before["properties"].items():
        if name not in after["properties"]:
            problems.append(f"{name} was removed")
        elif _shape(field) != _shape(after["properties"][name]):
            problems.append(f"{name} changed type")
        elif name in before.get("required", []) and name not in after.get("required", []):
            problems.append(f"{name} may now be missing")
    return problems


def _shape(field: Json) -> object:
    return field.get("type") or sorted(str(option.get("type")) for option in field["anyOf"])
