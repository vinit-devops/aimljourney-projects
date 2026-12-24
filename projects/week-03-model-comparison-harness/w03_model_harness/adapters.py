"""Translate each service's requests, replies, streams and errors into the shared types."""

import json
import re
from collections.abc import AsyncIterator

import httpx

from .contracts import Provider, Reply, Request, Triage
from .errors import ErrorClass, ProviderError, classify
from .fake_models import ASTER, BIRCH, CEDAR, FakeService, Json, Wire

FENCE = re.compile(r"```(?:json)?\s*\n(.*?)\n?```", re.DOTALL)


def _payload(request: Request) -> Json:
    metadata = {"request_id": request.request_id, "attempt": request.attempt}
    return {"text": request.text, "problems": request.problems, "metadata": metadata}


def _check(wire: Wire, stop: str | None) -> None:
    if kind := classify(wire.status, stop):
        raise ProviderError(kind, f"status {wire.status}, stop {stop}", wire.seconds)


def _reply(wire: Wire, json_text: str) -> Reply:
    usage = wire.body["usage"]
    return Reply(
        json_text=json_text,
        input_tokens=usage["input"],
        output_tokens=usage["output"],
        seconds=wire.seconds,
    )


class AsterAdapter:
    """Tool input arrives as an object. The service enforces the schema while writing."""

    name = "aster"

    def __init__(self, service: FakeService = ASTER) -> None:
        self.service = service

    async def complete(self, request: Request) -> Reply:
        wire = await self.service.send(_payload(request))
        _check(wire, wire.body.get("stop_reason"))
        return _reply(wire, json.dumps(wire.body["content"][0]["input"]))

    async def stream(self, request: Request) -> AsyncIterator[str]:
        async for event in self.service.events(_payload(request)):
            if event["type"] == "input_json_delta":
                yield event["partial_json"]


class BirchAdapter:
    """Arguments are a string. The JSON parses, but nothing checked it against the schema."""

    name = "birch"

    def __init__(self, service: FakeService = BIRCH) -> None:
        self.service = service

    async def complete(self, request: Request) -> Reply:
        wire = await self.service.send(_payload(request))
        choice = wire.body.get("choices", [{}])[0]
        _check(wire, choice.get("finish_reason"))
        return _reply(wire, choice["message"]["tool_calls"][0]["function"]["arguments"])

    async def stream(self, request: Request) -> AsyncIterator[str]:
        async for event in self.service.events(_payload(request)):
            for call in event["choices"][0]["delta"].get("tool_calls", []):
                yield call["function"]["arguments"]


class CedarAdapter:
    """Plain text only. Streaming sends everything so far each time, not the new part."""

    name = "cedar"

    def __init__(self, service: FakeService = CEDAR) -> None:
        self.service = service

    async def complete(self, request: Request) -> Reply:
        wire = await self.service.send(_payload(request))
        _check(wire, wire.body.get("done_reason"))
        text = wire.body["message"]["content"]
        found = FENCE.search(text)
        return _reply(wire, found.group(1) if found else text)

    async def stream(self, request: Request) -> AsyncIterator[str]:
        """Hold text back until the fence opens, and stop at the fence that closes it."""
        opening, sent = "```json\n", 0
        async for event in self.service.events(_payload(request)):
            _, fence, inside = event["text_so_far"].partition(opening)
            if not fence:
                continue
            body, closing, _ = inside.partition("\n```")
            # A trailing newline or backtick may be the start of the closing fence.
            safe = body if closing else body.rstrip("\n`")
            if len(safe) > sent:
                yield safe[sent:]
                sent = len(safe)


class OllamaAdapter:
    """Optional: a local Ollama server. The JSON Schema goes in the `format` field."""

    name = "ollama"

    def __init__(self, model: str, http: httpx.AsyncClient) -> None:
        self.model, self.http = model, http

    def _body(self, request: Request, stream: bool) -> Json:
        prompt = (
            "Triage this support ticket. Use null for order_id when the ticket has none. "
            f"Priorities: low for questions, high for harm or money lost.\n\n{request.text}"
        )
        if request.problems:
            prompt += "\n\nYour last reply was rejected: " + "; ".join(request.problems)
        return {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "format": Triage.model_json_schema(),
            "options": {"temperature": 0},
            "stream": stream,
        }

    async def complete(self, request: Request) -> Reply:
        try:
            response = await self.http.post("/api/chat", json=self._body(request, False))
        except httpx.TimeoutException as exc:
            raise ProviderError(ErrorClass.TIMEOUT, "no reply in time") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorClass.OVERLOADED, "cannot reach the server") from exc
        body = response.json() if response.status_code == 200 else {}
        seconds = body.get("total_duration", 0) / 1e9  # Reported in nanoseconds.
        _check(Wire(response.status_code, body, seconds), body.get("done_reason"))
        return Reply(
            json_text=body["message"]["content"],
            input_tokens=body.get("prompt_eval_count", 0),
            output_tokens=body.get("eval_count", 0),
            seconds=seconds,
        )

    async def stream(self, request: Request) -> AsyncIterator[str]:
        body = self._body(request, True)
        async with self.http.stream("POST", "/api/chat", json=body) as response:
            if kind := classify(response.status_code, None):
                raise ProviderError(kind, f"status {response.status_code}")
            async for line in response.aiter_lines():
                if line and (text := json.loads(line)["message"]["content"]):
                    yield text


def fake_providers() -> dict[str, Provider]:
    providers: list[Provider] = [AsterAdapter(), BirchAdapter(), CedarAdapter()]
    return {p.name: p for p in providers}
