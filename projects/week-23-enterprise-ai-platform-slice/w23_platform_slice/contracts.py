"""Version 1 of the public contract. The server, the SDK and the snapshot all come from here."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AnswerRequest(Contract):
    question: Annotated[str, Field(min_length=3, max_length=500)]


class Citation(Contract):
    document_id: str
    version: int
    quote: str


class Answer(Contract):
    run_id: str
    status: Literal["answered", "refused"]
    text: str
    citations: list[Citation]


class ActionRequest(Contract):
    """What the user asks for in their own words. The agent proposes the exact action."""

    instruction: Annotated[str, Field(min_length=3, max_length=500)]


class Refund(Contract):
    """The exact action. Approval covers these values and no others."""

    tool: Literal["refunds.create"] = "refunds.create"
    order_id: str
    amount_cents: Annotated[int, Field(gt=0)]


class ActionRun(Contract):
    run_id: str
    status: Literal["waiting_for_approval", "completed", "rejected", "denied"]
    reason: str
    proposal: Refund | None = None
    proposal_hash: str | None = None
    receipt: str | None = None


class DecisionRequest(Contract):
    decision: Literal["approve", "reject"]
    proposal_hash: str


class Actor(Contract):
    kind: Literal["user", "agent", "tool"]
    id: str


class AuditEvent(Contract):
    """Who did what, on whose behalf. `actors` starts with the person and ends with the doer."""

    sequence: int
    run_id: str
    request_id: str
    actors: list[Actor]
    action: str
    resource: str
    outcome: str
    previous_hash: str
    hash: str


class Problem(Contract):
    code: str
    message: str
    request_id: str
