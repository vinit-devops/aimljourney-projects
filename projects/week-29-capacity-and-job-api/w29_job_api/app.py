"""The HTTP boundary: authentication, status codes and Retry-After. Rules live in the store."""

import asyncio
import math
import random
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .contracts import Completion, Job, JobPage, JobRequest, Lease, LeaseUpdate, State
from .cursor import BadCursor, Position, seal, unseal
from .store import JobStore, KeyReused, Limits, LostLease, QueueFull

# Public local values so the examples work. A real service loads secrets from a secret manager.
LOCAL_KEYS = {"local-acme": "acme", "local-birch": "birch"}
LOCAL_WORKER_KEY = "local-worker"
LOCAL_CURSOR_KEY = b"local-cursor-signing-key"


@dataclass
class Settings:
    tenants: Mapping[str, str] = field(default_factory=lambda: dict(LOCAL_KEYS))
    worker_key: str = LOCAL_WORKER_KEY
    cursor_key: bytes = LOCAL_CURSOR_KEY
    jobs_per_second: float = 4.0  # what the workers can finish, from the capacity model
    draining: bool = False


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int = 0) -> None:
        self.status, self.code, self.message = status, code, message
        self.headers = {"Retry-After": str(retry_after)} if retry_after else {}


def _problem(status: int, code: str, message: str, headers: dict[str, str]) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


def create_app(store: JobStore, settings: Settings | None = None, **options: Any) -> FastAPI:  # noqa: ANN401
    config = settings or Settings()
    app = FastAPI(title="Larkfield job API", version="1.0.0", **options)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _problem(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        where = ".".join(str(part) for part in exc.errors()[0]["loc"])
        return _problem(422, "invalid_request", f"{where}: {exc.errors()[0]['msg']}", {})

    async def tenant(x_api_key: Annotated[str, Header()] = "") -> str:
        if (name := config.tenants.get(x_api_key)) is None:
            raise ApiError(401, "unauthenticated", "send a valid X-API-Key")
        return name

    async def worker(x_worker_key: Annotated[str, Header()] = "") -> None:
        if x_worker_key != config.worker_key:
            raise ApiError(401, "unauthenticated", "send a valid X-Worker-Key")

    AsWorker = [Depends(worker)]

    @app.post("/v1/jobs", status_code=202)
    async def submit(
        body: JobRequest,
        owner: Annotated[str, Depends(tenant)],
        response: Response,
        idempotency_key: Annotated[str, Header(min_length=8, max_length=100)],
    ) -> Job:
        if config.draining:
            raise ApiError(503, "draining", "this instance is shutting down", 5)
        try:
            job, created = store.submit(owner, idempotency_key, body)
        except KeyReused as exc:
            raise ApiError(422, "key_reused", "this key was used for another request") from exc
        except QueueFull as exc:
            # How long the present queue takes to drain. An honest hint beats a constant.
            wait = min(300, max(1, math.ceil(exc.depth / config.jobs_per_second)))
            if exc.scope == "tenant":
                raise ApiError(429, "tenant_queue_full", "you have too many queued", wait) from exc
            raise ApiError(503, "service_queue_full", "the service is full", wait) from exc
        response.headers["Location"] = f"/v1/jobs/{job.id}"
        response.headers["Idempotent-Replay"] = "false" if created else "true"
        return job

    @app.get("/v1/jobs/{job_id}")
    async def read(job_id: str, owner: Annotated[str, Depends(tenant)]) -> Job:
        if (job := store.get(owner, job_id)) is None:
            raise ApiError(404, "not_found", "no such job")  # same answer for another tenant's job
        return job

    @app.get("/v1/jobs")
    async def listing(
        owner: Annotated[str, Depends(tenant)],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        cursor: str | None = None,
        state: State | None = None,
    ) -> JobPage:
        try:
            after = unseal(config.cursor_key, owner, state, cursor) if cursor else None
        except BadCursor as exc:
            raise ApiError(400, "bad_cursor", str(exc)) from exc
        # One extra row tells us whether another page exists without a count query.
        rows = store.page(owner, limit + 1, after, state)
        items, more = rows[:limit], len(rows) > limit
        last = Position(items[-1].created_ms, items[-1].id) if more else None
        return JobPage(
            items=items, next_cursor=last and seal(config.cursor_key, owner, state, last)
        )

    @app.post("/v1/leases", dependencies=AsWorker, response_model=Lease | None)
    async def take(response: Response) -> Lease | Response:
        return store.lease() or Response(status_code=204)

    @app.post("/v1/jobs/{job_id}/heartbeat", dependencies=AsWorker)
    async def heartbeat(job_id: str, body: LeaseUpdate) -> dict[str, int]:
        try:
            return {"expires_ms": store.heartbeat(job_id, body.fence)}
        except LostLease as exc:
            raise ApiError(409, "lost_lease", "stop: this lease is no longer yours") from exc

    @app.post("/v1/jobs/{job_id}/complete", dependencies=AsWorker, status_code=204)
    async def complete(job_id: str, body: Completion) -> None:
        try:
            store.finish(job_id, body.fence, body.ok, body.result)
        except LostLease as exc:
            raise ApiError(409, "lost_lease", "result refused: a newer lease exists") from exc

    return app


def wall_ms() -> int:
    return time.time_ns() // 1_000_000


def local_app() -> FastAPI:
    """App factory for uvicorn, with simulated workers inside, so k6 has something to push on."""
    folder = Path(".runs")
    folder.mkdir(exist_ok=True)
    store = JobStore(folder / "jobs.db", wall_ms, Limits(queue=120, tenant_queue=60))

    async def work() -> None:
        while True:
            if (lease := store.lease()) is None:
                await asyncio.sleep(0.05)
                continue
            await asyncio.sleep(random.expovariate(1 / 2.0))
            try:
                store.finish(lease.job.id, lease.fence, True, "simulated summary")
            except LostLease:
                continue  # someone else finished it

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [asyncio.create_task(work()) for _ in range(8)]
        yield
        for task in tasks:
            task.cancel()
        store.close()

    return create_app(store, lifespan=lifespan)
