"""The HTTP edge: identity, validation, status codes. No business rule lives here."""

from collections.abc import Awaitable, Callable, Mapping
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .contracts import (
    ActionRequest,
    ActionRun,
    Answer,
    AnswerRequest,
    AuditEvent,
    DecisionRequest,
    Problem,
)
from .ports import PlatformError, User
from .runtime import Platform

STATUS = {
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "key_reused": 409,
    "already_decided": 409,
    "proposal_changed": 409,
    "invalid_request": 422,
    "budget_exhausted": 429,
    "model_unavailable": 503,
}


def current_user(request: Request, authorization: Annotated[str, Header()] = "") -> User:
    users: Mapping[str, User] = request.app.state.users
    user = users.get(authorization.removeprefix("Bearer "))
    if user is None:
        raise PlatformError("unauthenticated", "send a valid bearer token")
    return user


Caller = Annotated[User, Depends(current_user)]


def create_app(
    platform: Platform, users: Mapping[str, User], new_request_id: Callable[[], str]
) -> FastAPI:
    app = FastAPI(
        title="AI platform slice",
        version="1.0.0",
        responses={"4XX": {"model": Problem}, "5XX": {"model": Problem}},
    )

    app.state.users = users

    def problem(request: Request, code: str, message: str) -> JSONResponse:
        body = Problem(code=code, message=message, request_id=request.state.request_id)
        return JSONResponse(body.model_dump(), STATUS[code])

    @app.middleware("http")
    async def request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = new_request_id()
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        return response

    @app.exception_handler(PlatformError)
    async def known_failure(request: Request, exc: PlatformError) -> JSONResponse:
        return problem(request, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Name the fields, but never echo the values: they may hold personal data.
        fields = ", ".join(".".join(map(str, e["loc"])) for e in exc.errors())
        return problem(request, "invalid_request", f"check {fields}")

    @app.post("/v1/answers", operation_id="ask")
    async def ask(body: AnswerRequest, user: Caller, request: Request) -> Answer:
        return await platform.answer(user, body.question, request.state.request_id)

    @app.post("/v1/actions", operation_id="request_action")
    async def request_action(
        body: ActionRequest,
        user: Caller,
        request: Request,
        idempotency_key: Annotated[str, Header(min_length=8, max_length=80)],
    ) -> ActionRun:
        return await platform.request_action(
            user, body.instruction, idempotency_key, request.state.request_id
        )

    @app.post("/v1/actions/{run_id}/decision", operation_id="decide")
    async def decide(
        run_id: str, body: DecisionRequest, user: Caller, request: Request
    ) -> ActionRun:
        return await platform.decide(user, run_id, body, request.state.request_id)

    @app.get("/v1/runs/{run_id}/audit", operation_id="audit")
    async def audit(run_id: str, user: Caller) -> list[AuditEvent]:
        return platform.audit(user, run_id)

    return app
