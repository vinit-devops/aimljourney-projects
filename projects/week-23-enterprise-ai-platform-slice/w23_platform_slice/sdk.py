"""A small typed client. It knows the public contract and nothing about the server's insides."""

import uuid
from collections.abc import Mapping
from typing import Literal, Self

import httpx
from pydantic import TypeAdapter, ValidationError

from .contracts import (
    ActionRequest,
    ActionRun,
    Answer,
    AnswerRequest,
    AuditEvent,
    Contract,
    DecisionRequest,
    Problem,
)


class ApiError(Exception):
    def __init__(self, status: int, problem: Problem) -> None:
        super().__init__(f"{status} {problem.code}: {problem.message} ({problem.request_id})")
        self.status = status
        self.problem = problem


class PlatformClient:
    def __init__(self, http: httpx.AsyncClient, token: str, attempts: int = 3) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}"}
        self._attempts = attempts

    def as_user(self, token: str) -> Self:
        return type(self)(self._http, token, self._attempts)

    async def _send(
        self, method: str, path: str, body: Contract | None = None, extra: Mapping[str, str] = {}
    ) -> bytes:
        """Retry 503 only. Safe because actions always carry an idempotency key.

        Replies are read with extra="ignore", so a server may add fields without breaking us.
        """
        content = body.model_dump_json() if body else None
        headers = {**self._headers, **extra, "Content-Type": "application/json"}
        reply = await self._http.request(method, path, content=content, headers=headers)
        for _ in range(self._attempts - 1):
            if reply.status_code != 503:
                break
            reply = await self._http.request(method, path, content=content, headers=headers)
        if reply.is_success:
            return reply.content
        try:
            problem = Problem.model_validate_json(reply.content)
        except ValidationError:  # a proxy in between may answer with something else
            problem = Problem(code="unknown", message=reply.reason_phrase, request_id="unknown")
        raise ApiError(reply.status_code, problem)

    async def ask(self, question: str) -> Answer:
        return Answer.model_validate_json(
            await self._send("POST", "/v1/answers", AnswerRequest(question=question)),
            extra="ignore",
        )

    async def request_action(self, instruction: str, key: str | None = None) -> ActionRun:
        extra = {"Idempotency-Key": key or str(uuid.uuid4())}
        body = ActionRequest(instruction=instruction)
        reply = await self._send("POST", "/v1/actions", body, extra)
        return ActionRun.model_validate_json(reply, extra="ignore")

    async def decide(self, run: ActionRun, decision: Literal["approve", "reject"]) -> ActionRun:
        """Send back the hash of the proposal the person saw, so a changed one is refused."""
        body = DecisionRequest(decision=decision, proposal_hash=run.proposal_hash or "")
        path = f"/v1/actions/{run.run_id}/decision"
        return ActionRun.model_validate_json(await self._send("POST", path, body), extra="ignore")

    async def audit(self, run_id: str) -> list[AuditEvent]:
        reply = await self._send("GET", f"/v1/runs/{run_id}/audit")
        return TypeAdapter(list[AuditEvent]).validate_json(reply, extra="ignore")
