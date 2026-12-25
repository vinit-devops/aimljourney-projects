"""Stand-in servers. They check each request, then answer with a hand-written payload.

The payloads follow the providers' public documentation. Nobody captured them from a live
service, so they show the documented shape and not every detail of real traffic.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .bedrock import BedrockModel
from .vertex import VertexModel

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
PROVIDERS = ("vertex", "bedrock")
_REQUIRED = {"vertex": {"contents"}, "bedrock": {"messages"}}
_KNOWN = {
    "vertex": {"contents", "systemInstruction", "generationConfig", "tools", "safetySettings"},
    "bedrock": {"messages", "system", "inferenceConfig", "guardrailConfig", "toolConfig"},
}


def payload(provider: str, scenario: str) -> tuple[int, Any]:
    entry = json.loads((FIXTURES / f"{provider}.json").read_text())[scenario]
    return entry["status"], entry["body"]


def _numbers(text: str, size: int) -> list[float]:
    """Repeatable values from a hash. They carry no meaning and are not of unit length."""
    digest = hashlib.sha256(text.encode()).digest()
    return [digest[i % 32] / 100 - 1.2 + i % 7 / 10 for i in range(size)]


def _embedding(request: httpx.Request, body: dict[str, Any]) -> httpx.Response | None:
    if request.url.path.endswith(":predict"):
        size = body["parameters"]["outputDimensionality"]
        predictions = [
            {
                "embeddings": {
                    "values": _numbers(i["content"], size),
                    "statistics": {"truncated": False, "token_count": len(i["content"].split())},
                }
            }
            for i in body["instances"]
        ]
        return httpx.Response(200, json={"predictions": predictions})
    if request.url.path.endswith("/invoke"):
        values = _numbers(body["inputText"], body["dimensions"])
        count = len(body["inputText"].split())
        return httpx.Response(200, json={"embedding": values, "inputTextTokenCount": count})
    return None


def server(provider: str, scenario: str) -> Callable[[httpx.Request], httpx.Response]:
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if (reply := _embedding(request, body)) and scenario == "answer":
            return reply
        wrong = (_REQUIRED[provider] - set(body)) | (set(body) - _KNOWN[provider])
        if reply is None and wrong:  # catches an adapter that invents or forgets a field
            return httpx.Response(400, json={"message": f"check {sorted(wrong)}"})
        status, content = payload(provider, scenario)
        if isinstance(content, str):
            return httpx.Response(status, text=content)
        return httpx.Response(status, json=content)

    return answer


def connect(
    provider: str, scenario: str = "answer", batch: int = 5, guardrail: bool = True
) -> VertexModel | BedrockModel:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(server(provider, scenario)),
        base_url=f"https://{provider}.example.com",
    )
    if provider == "vertex":
        return VertexModel(
            http, "example-project", "europe-west4", "chat-model", "embed-model", batch
        )
    attached = ("example-guardrail", "1") if guardrail else None
    return BedrockModel(http, "example.chat-model-v1:0", guardrail=attached)
