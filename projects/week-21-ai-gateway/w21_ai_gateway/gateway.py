"""The order of checks, and the rules for falling back to another path."""

import asyncio
import math
import uuid
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from typing import Literal

from .breaker import Breaker, Clock
from .contracts import (
    Catalog,
    CatalogEntry,
    ChatRequest,
    ChatResponse,
    ModelPath,
    Platform,
    Tenant,
    Usage,
)
from .ledger import Ledger
from .providers import Provider, ProviderDown, ProviderRejected, Tokens, count_tokens

HOLD_SECONDS = 300
CACHE_SECONDS = 600
# Our word count is not the provider's tokenizer, so reserve more input than we counted.
INPUT_MARGIN = 1.5


class GatewayError(Exception):
    def __init__(
        self, status: int, code: str, message: str, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class Job:
    """An admitted request. Its money is already reserved."""

    id: str
    tenant: Tenant
    request: ChatRequest
    paths: list[ModelPath]


@dataclass(frozen=True)
class Event:
    """`restart` tells a buffering reader to drop what it has. A live stream never gets one."""

    kind: Literal["piece", "restart", "done", "error"]
    text: str = ""
    response: ChatResponse | None = None


class Gateway:
    def __init__(
        self,
        platform: Platform,
        ledger: Ledger,
        providers: Mapping[str, Provider],
        clock: Clock,
        idle_timeout: float = 10.0,
        reserve: bool = True,
    ) -> None:
        self.platform = platform
        self.ledger = ledger
        self.providers = providers
        self.clock = clock
        self.idle_timeout = idle_timeout
        self.reserve = reserve  # False exists to demonstrate the race. Never use it for real.
        self.breakers = {p.name: Breaker(clock) for p in platform.paths}

    def catalog(self, tenant: Tenant) -> Catalog:
        fields = set(CatalogEntry.model_fields)
        visible = [s for s in self.platform.services if s.alias in tenant.aliases]
        return Catalog(services=[CatalogEntry(**s.model_dump(include=fields)) for s in visible])

    def admit(self, tenant: Tenant, request: ChatRequest, key: str | None) -> Job | ChatResponse:
        """All checks that cost nothing come first. Money is reserved last."""
        now = self.clock()
        wait = self.ledger.take_token(
            tenant.name, tenant.bucket_size, tenant.refill_per_second, now
        )
        if wait:
            raise GatewayError(429, "rate_limited", "too many requests", retry_after=wait)
        self.ledger.sweep(now)
        service = next((s for s in self.platform.services if s.alias == request.model), None)
        if service is None or service.alias not in tenant.aliases:
            # The same answer in both cases, so nobody can probe for services they cannot use.
            raise GatewayError(404, "unknown_model", f"no service {request.model!r} for you")
        if request.max_output_tokens > service.max_output_tokens:
            limit = service.max_output_tokens
            raise GatewayError(422, "output_limit", f"{service.alias} allows {limit} tokens")
        paths = [
            p
            for name in service.paths
            for p in self.platform.paths
            if p.name == name and not (tenant.data_must_stay and p.leaves_account)
        ]
        if not paths:
            raise GatewayError(403, "no_allowed_path", "data rules exclude every path")

        digest = request.digest()
        if request.allow_cache and (hit := self.ledger.cached(tenant.name, digest, now)):
            return self._again(hit, "cache")
        job = Job(uuid.uuid4().hex, tenant, request, paths)
        hold = max(self._worst(job, p) for p in paths) if self.reserve else 0
        limit = tenant.budget_nanodollars - (0 if self.reserve else 1)
        opened = self.ledger.open(job.id, tenant.name, hold, limit, now + HOLD_SECONDS, key, digest)
        if opened == "held":
            return job
        if opened == "over_budget":
            raise GatewayError(402, "budget_exhausted", "the budget cannot cover this request")
        if opened == "in_progress":
            raise GatewayError(409, "in_progress", "this key is still being answered", 1)
        if opened == "key_reused":
            raise GatewayError(422, "key_reused", "this key belongs to a different request")
        return self._again(opened, "replay")

    async def answer(self, job: Job) -> ChatResponse:
        """Buffer the whole answer. Nothing has reached the client, so a restart is allowed."""
        async for event in self.events(job, live=False):
            if event.response:
                return event.response
        raise AssertionError("events() ends with a response or an exception")

    async def events(self, job: Job, live: bool) -> AsyncGenerator[Event]:
        """Try the paths in order.

        On a live stream, no fallback happens after the first piece: the client would see the
        start of one answer and the end of another.
        """
        charged = 0  # for attempts that produced text and then broke
        pieces: list[str] = []
        running: ModelPath | None = None
        closed = False
        problems: list[str] = []
        counted = count_tokens(job.request.text)
        try:
            for path in job.paths:
                breaker = self.breakers[path.name]
                if not breaker.allow():
                    problems.append(f"{path.name}: circuit open")
                    continue
                if charged and not self._extend(job, charged + self._worst(job, path)):
                    breaker.abandon()
                    problems.append("the budget cannot cover another attempt")
                    break
                pieces, running = [], path
                stream = self.providers[path.name].stream(job.request)
                try:
                    while True:
                        async with asyncio.timeout(self.idle_timeout):
                            chunk = await anext(stream)
                        if isinstance(chunk, Tokens):
                            break
                        pieces.append(chunk)
                        yield Event("piece", chunk)
                except ProviderRejected as exc:
                    breaker.success()  # it answered properly, the request was the problem
                    running = None
                    raise GatewayError(400, "rejected", str(exc)) from exc
                except (ProviderDown, TimeoutError, StopAsyncIteration) as exc:
                    breaker.failure()
                    running = None
                    reason = "no data in time" if isinstance(exc, TimeoutError) else str(exc)
                    problems.append(f"{path.name}: {reason or 'stream ended early'}")
                    if pieces:
                        # The provider wrote this text and will bill it. The final count never
                        # arrived, so this is an estimate.
                        charged += path.cost(counted, count_tokens("".join(pieces)))
                        if live:
                            break
                        yield Event("restart")
                    continue
                finally:
                    await stream.aclose()

                breaker.success()
                running = None
                cost = charged + path.cost(chunk.input, chunk.output)
                response = ChatResponse(
                    id=job.id,
                    model=job.request.model,
                    text="".join(pieces).strip(),
                    usage=Usage(
                        input_tokens=chunk.input, output_tokens=chunk.output, cost_nanodollars=cost
                    ),
                )
                self._finish(job, cost, response, estimated=charged > 0)
                closed = True
                yield Event("done", response=response)
                return

            self.ledger.settle(job.id, charged, estimated=charged > 0)
            closed = True
            message = "no path could answer (" + "; ".join(problems) + ")"
            if live and pieces:
                yield Event("error", message)
                return
            raise GatewayError(503, "unavailable", message, retry_after=30)
        finally:
            # Reached with `closed` false when the client left or the request was rejected.
            if running:
                self.breakers[running.name].abandon()
                charged += running.cost(counted, count_tokens("".join(pieces)))
            if not closed:
                self.ledger.settle(job.id, charged, estimated=charged > 0)

    def _worst(self, job: Job, path: ModelPath) -> int:
        counted = math.ceil(count_tokens(job.request.text) * INPUT_MARGIN)
        return path.cost(counted, job.request.max_output_tokens)

    def _extend(self, job: Job, hold: int) -> bool:
        return self.ledger.extend(job.id, job.tenant.name, hold, job.tenant.budget_nanodollars)

    def _finish(self, job: Job, cost: int, response: ChatResponse, estimated: bool) -> None:
        stored = response.model_dump_json()
        self.ledger.settle(job.id, cost, estimated=estimated, response=stored)
        if job.request.allow_cache:
            expires = self.clock() + CACHE_SECONDS
            self.ledger.remember(job.tenant.name, job.request.digest(), stored, expires)

    @staticmethod
    def _again(stored: str, source: Literal["cache", "replay"]) -> ChatResponse:
        response = ChatResponse.model_validate_json(stored)
        free = response.usage.model_copy(update={"cost_nanodollars": 0})
        return response.model_copy(update={"served_from": source, "usage": free})
