"""The HTTP layer: who is calling, which status code, and how a stream looks on the wire."""

import hashlib
import json
import math
from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .contracts import Catalog, ChatRequest, ChatResponse, ErrorBody, ErrorResponse, Tenant
from .gateway import Event, Gateway, GatewayError


def create_app(gateway: Gateway) -> FastAPI:
    app = FastAPI(title="AI gateway", version="1.0.0")
    # Looking up a hash avoids comparing secrets character by character.
    by_key = {_hash(t.api_key): t for t in gateway.platform.tenants}

    def caller(authorization: Annotated[str, Header()] = "") -> Tenant:
        tenant = by_key.get(_hash(authorization.removeprefix("Bearer ")))
        if tenant is None:
            raise GatewayError(401, "unknown_key", "send a valid key as a bearer token")
        return tenant

    @app.exception_handler(GatewayError)
    async def refuse(_: Request, error: GatewayError) -> JSONResponse:
        headers = {}
        if error.retry_after:
            headers["Retry-After"] = str(math.ceil(error.retry_after))
        return _error(error.status, error.code, error.message, headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        # Name the field, but do not echo the prompt back into logs and error trackers.
        fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in error.errors())
        return _error(422, "invalid_request", f"check these fields: {fields}")

    @app.post("/v1/chat", response_model=ChatResponse)
    async def chat(
        body: ChatRequest,
        tenant: Annotated[Tenant, Depends(caller)],
        idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
    ) -> Response | ChatResponse:
        admitted = gateway.admit(tenant, body, idempotency_key)
        if not body.stream:
            if isinstance(admitted, ChatResponse):
                return admitted
            return await gateway.answer(admitted)
        if isinstance(admitted, ChatResponse):
            events = _finished(admitted)
        else:
            events = gateway.events(admitted, live=True)
        # Wait for the first event before choosing a status code. Afterwards it is too late.
        first = await anext(events)
        return StreamingResponse(_wire(first, events), media_type="text/event-stream")

    @app.get("/v1/catalog")
    async def catalog(tenant: Annotated[Tenant, Depends(caller)]) -> Catalog:
        return gateway.catalog(tenant)

    @app.get("/v1/usage")
    async def usage(tenant: Annotated[Tenant, Depends(caller)]) -> dict[str, int]:
        return {"budget": tenant.budget_nanodollars, **gateway.ledger.usage(tenant.name)}

    return app


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _error(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


async def _finished(response: ChatResponse) -> AsyncGenerator[Event]:
    yield Event("piece", response.text)
    yield Event("done", response=response)


async def _wire(first: Event, rest: AsyncGenerator[Event]) -> AsyncGenerator[str]:
    try:
        yield _frame(first)
        async for event in rest:
            yield _frame(event)
    finally:
        await rest.aclose()  # settles the bill when the client hangs up


def _frame(event: Event) -> str:
    data = event.response.model_dump() if event.response else {"text": event.text}
    return f"event: {event.kind}\ndata: {json.dumps(data)}\n\n"
