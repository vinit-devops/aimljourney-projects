"""HTTP API: start a run, follow its events, share it, read its audit trail."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .agent import run_agent
from .schema import Json
from .store import Run, Store
from .stream import Broker, stream

# Demo identities for a server on your own machine. Real tokens come from an identity provider.
USERS = {"demo-amina": "amina", "demo-ben": "ben", "demo-auditor": "auditor"}


@dataclass
class Service:
    store: Store
    broker: Broker = field(default_factory=Broker)
    heartbeat: float = 15.0
    step_delay: float = 0.0
    tasks: set[asyncio.Task[None]] = field(default_factory=set)

    def start(self, run_id: str, goal: str) -> None:
        work = run_agent(self.store, self.broker, run_id, goal, self.step_delay)
        task = asyncio.create_task(work)
        self.tasks.add(task)  # The event loop only keeps weak references to tasks.
        task.add_done_callback(self.tasks.discard)


class NewRun(BaseModel):
    goal: str = Field(min_length=3, max_length=200)


class Share(BaseModel):
    viewer: str
    allow: bool = True


class Login(BaseModel):
    token: str


def current_user(
    authorization: Annotated[str | None, Header()] = None,
    session: Annotated[str | None, Cookie()] = None,
) -> str:
    token = (authorization or "").removeprefix("Bearer ") or session or ""
    if token not in USERS:
        raise HTTPException(401, "sign in first")
    return USERS[token]


User = Annotated[str, Depends(current_user)]


def create_app(service: Service) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        service.store.fail_interrupted()
        yield
        for task in service.tasks:
            task.cancel()

    app = FastAPI(title="Agent run events", lifespan=lifespan)
    store = service.store

    def visible_run(run_id: str, user: str) -> Run:
        if store.may_read(run_id, user):
            return store.run(run_id)
        store.audit(user, "stream.read", run_id, "denied", {})
        # Same answer for "missing" and "not yours", so ids can't be probed.
        raise HTTPException(404, "no such run")

    @app.get("/")
    async def page() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static/index.html")

    @app.post("/session", status_code=204)
    async def sign_in(login: Login, response: Response) -> None:
        if login.token not in USERS:
            raise HTTPException(401, "unknown token")
        # EventSource can't set headers. A cookie works, and keeps the token out of the URL.
        response.set_cookie("session", login.token, httponly=True, samesite="strict")

    @app.post("/runs", status_code=201)
    async def create_run(body: NewRun, user: User) -> Json:
        run_id = f"run-{uuid4().hex[:12]}"
        store.create_run(run_id, user)
        service.start(run_id, body.goal)
        return {"id": run_id}

    @app.get("/runs/{run_id}")
    async def snapshot(run_id: str, user: User) -> Json:
        return visible_run(run_id, user).snapshot()

    @app.post("/runs/{run_id}/share", status_code=204)
    async def share(run_id: str, body: Share, user: User) -> None:
        if visible_run(run_id, user).owner != user:
            raise HTTPException(403, "only the owner can share a run")
        store.share(run_id, user, body.viewer, allow=body.allow)

    @app.get("/runs/{run_id}/events")
    async def events(
        run_id: str,
        user: User,
        request: Request,
        last_event_id: Annotated[str | None, Header()] = None,
        version: int = 2,
    ) -> Response:
        run = visible_run(run_id, user)
        cursor = last_event_id or "0"
        if not (cursor.isascii() and cursor.isdigit() and len(cursor) < 16):
            raise HTTPException(400, "Last-Event-ID must be a number this server sent")
        after = int(cursor)
        store.audit(user, "stream.read", run_id, "allowed", {"after": after})
        if run.finished and after == run.last_seq:
            return Response(status_code=204)  # 204 tells EventSource to stop reconnecting.
        body = stream(
            store, service.broker, run_id, user, after, service.heartbeat, client_version=version
        )
        return StreamingResponse(
            body,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/runs/{run_id}/audit")
    async def audit(run_id: str, user: User) -> list[Json]:
        if user != "auditor":
            store.audit(user, "audit.read", run_id, "denied", {})
            raise HTTPException(403, "auditors only")
        return store.audit_rows(run_id)

    return app


def local_app() -> FastAPI:
    """Factory for uvicorn. Keeps its database in .runs/, which git ignores."""
    folder = Path(".runs")
    folder.mkdir(exist_ok=True)
    return create_app(Service(Store(folder / "events.sqlite3"), step_delay=1.0))
