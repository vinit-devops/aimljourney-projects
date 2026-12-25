"""The public v1 contract. Unknown fields are refused so a typo is an error, not a silent no-op."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class State(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class JobRequest(Strict):
    kind: Literal["summarise", "transcribe"]
    document: Annotated[str, Field(min_length=1, max_length=200)]


class Job(Strict):
    id: str
    kind: str
    document: str
    state: State
    created_ms: int
    attempts: int
    result: str | None = None


class JobPage(Strict):
    items: list[Job]
    next_cursor: str | None


class Lease(Strict):
    job: Job
    fence: int
    expires_ms: int


class LeaseUpdate(Strict):
    """What a worker sends. The fence proves which lease the worker thinks it holds."""

    fence: Annotated[int, Field(ge=1)]


class Completion(LeaseUpdate):
    ok: bool = True
    result: Annotated[str, Field(max_length=2000)] = ""


class Resource(Strict):
    name: str
    limit: Annotated[float, Field(gt=0)]
    per_job: Annotated[float, Field(gt=0)]
    unit: Literal["per_minute", "per_second", "concurrent"]


class Plan(Strict):
    note: str
    arrivals_per_second: Annotated[float, Field(gt=0)]
    job_seconds: Annotated[float, Field(gt=0)]
    workers: Annotated[int, Field(ge=1)]
    queue_limit: Annotated[int, Field(ge=1)]
    tenant_queue_limit: Annotated[int, Field(ge=1)]
    target_utilisation: Annotated[float, Field(gt=0, lt=1)]
    wait_target_seconds: Annotated[float, Field(gt=0)]
    resources: list[Resource]


def load_plan() -> Plan:
    return Plan.model_validate_json((FIXTURES / "capacity.json").read_text())
