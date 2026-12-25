"""Gemini on Vertex AI: `generateContent` for text and `predict` for embeddings.

The HTTP client must already carry a base URL and a Google access token. This module only
translates.
"""

import httpx

from .contracts import (
    Capability,
    Citation,
    EmbedReply,
    EmbedRequest,
    Finish,
    GenerateReply,
    GenerateRequest,
    Harm,
    Level,
    Loss,
    ManagedSearch,
    ProviderError,
    Rating,
    Safety,
    Unsupported,
    Usage,
    unit_length,
)
from .wire import Json, post

_FINISH: dict[str, Finish] = {
    "STOP": "complete",
    "MAX_TOKENS": "length",
    "SAFETY": "blocked",
    "RECITATION": "blocked",
    "BLOCKLIST": "blocked",
    "PROHIBITED_CONTENT": "blocked",
    "SPII": "blocked",
}
_HARM: dict[str, Harm] = {
    "HARM_CATEGORY_HATE_SPEECH": "hate",
    "HARM_CATEGORY_HARASSMENT": "harassment",
    "HARM_CATEGORY_SEXUALLY_EXPLICIT": "sexual",
    "HARM_CATEGORY_DANGEROUS_CONTENT": "dangerous",
}
_LEVEL: dict[str, Level] = {
    "NEGLIGIBLE": "negligible",
    "LOW": "low",
    "MEDIUM": "medium",
    "HIGH": "high",
}


def _character(part: str, offset: int) -> int:
    """Gemini counts UTF-8 bytes. An offset inside a character moves to that character's start."""
    return len(part.encode()[:offset].decode(errors="ignore"))


class VertexModel:
    name = "vertex"
    capabilities: frozenset[Capability] = frozenset(
        {
            "generate",
            "cite_managed_search",
            "safety_ratings",
            "embed",
            "embed_for_task",
            "embed_in_batches",
        }
    )

    def __init__(
        self,
        http: httpx.AsyncClient,
        project: str,
        location: str,
        model: str,
        embedding_model: str,
        embedding_batch: int = 5,
    ) -> None:
        if embedding_batch < 1:
            raise ValueError("a batch holds at least one text")
        self._http = http
        self._base = f"/v1/projects/{project}/locations/{location}/publishers/google/models"
        self._model = model
        self._embedding_model = embedding_model
        self._batch = embedding_batch

    @staticmethod
    def _detail(data: Json) -> str:
        error = data.get("error", {})
        return f"{error.get('status', 'unknown')}: {error.get('message', '')}"

    def body(self, request: GenerateRequest) -> Json:
        roles = {"user": "user", "assistant": "model"}
        body: Json = {
            "contents": [
                {"role": roles[m.role], "parts": [{"text": m.text}]} for m in request.messages
            ],
            "generationConfig": {
                "maxOutputTokens": request.max_output_tokens,
                "temperature": request.temperature,
            },
        }
        if request.system:
            body["systemInstruction"] = {"parts": [{"text": request.system}]}
        if isinstance(request.grounding, ManagedSearch):
            store = {"datastore": request.grounding.datastore}
            body["tools"] = [{"retrieval": {"vertexAiSearch": store}}]
        elif request.grounding:
            # Pasting the documents into the prompt would work, but no citations would come back.
            raise Unsupported(self.name, "cite_supplied_documents")
        return body

    async def generate(self, request: GenerateRequest) -> GenerateReply:
        path = f"{self._base}/{self._model}:generateContent"
        data = await post(self._http, self.name, path, self.body(request), self._detail)
        try:
            return self._read(data)
        except (KeyError, TypeError, IndexError, AttributeError, ValueError) as exc:
            raise ProviderError("bad_reply", self.name, f"unexpected shape: {exc!r}") from exc

    def _read(self, data: Json) -> GenerateReply:
        count = data.get("usageMetadata", {})
        usage = Usage(
            input_tokens=count.get("promptTokenCount", 0),
            output_tokens=count.get("candidatesTokenCount", 0),
        )
        if not data.get("candidates"):
            # A blocked prompt has no candidates at all. The reason sits somewhere else.
            feedback = data["promptFeedback"]
            safety, losses = self._safety(feedback)
            return GenerateReply(
                text="",
                finish="blocked",
                provider_finish=f"prompt:{feedback['blockReason']}",
                usage=usage,
                safety=safety,
                losses=tuple(losses),
            )
        candidate = data["candidates"][0]
        parts = [p.get("text", "") for p in candidate.get("content", {}).get("parts", [])]
        reason = candidate["finishReason"]
        safety, losses = self._safety(candidate)
        citations = self._citations(candidate.get("groundingMetadata", {}), parts, losses)
        finish = _FINISH.get(reason, "other")
        return GenerateReply(
            text="" if finish == "blocked" else "".join(parts),
            finish=finish,
            provider_finish=reason,
            usage=usage,
            citations=() if finish == "blocked" else tuple(citations),
            safety=safety,
            losses=tuple(losses),
        )

    @staticmethod
    def _safety(holder: Json) -> tuple[Safety, list[Loss]]:
        raw = holder.get("safetyRatings", [])
        ratings = tuple(
            Rating(
                harm=_HARM.get(r["category"], "other"),
                level=_LEVEL.get(r["probability"], "low"),
                blocked=r.get("blocked", False),
            )
            for r in raw
        )
        losses: list[Loss] = []
        if any("severity" in r for r in raw):
            reason = "Gemini rates probability and severity apart, the contract keeps probability"
            losses.append(Loss(field="safety.severity", reason=reason))
        return Safety(assessed=bool(raw), ratings=ratings), losses

    @staticmethod
    def _citations(metadata: Json, parts: list[str], losses: list[Loss]) -> list[Citation]:
        chunks = metadata.get("groundingChunks", [])
        found: list[Citation] = []
        for support in metadata.get("groundingSupports", []):
            segment = support["segment"]
            number = segment.get("partIndex", 0)
            before = sum(len(p) for p in parts[:number])
            start = before + _character(parts[number], segment.get("startIndex", 0))
            end = before + _character(parts[number], segment["endIndex"])
            for index in support["groundingChunkIndices"]:
                source = chunks[index].get("retrievedContext") or chunks[index]["web"]
                title, uri = source.get("title", ""), source.get("uri")
                found.append(Citation(start=start, end=end, title=title, uri=uri))
        if any("confidenceScores" in s for s in metadata.get("groundingSupports", [])):
            reason = "the contract has no score for how well a source supports a sentence"
            losses.append(Loss(field="citations.confidence", reason=reason))
        return found

    async def embed(self, request: EmbedRequest) -> EmbedReply:
        task = {"query": "RETRIEVAL_QUERY", "document": "RETRIEVAL_DOCUMENT"}[request.task]
        path = f"{self._base}/{self._embedding_model}:predict"
        vectors: list[tuple[float, ...]] = []
        tokens = calls = 0
        for first in range(0, len(request.texts), self._batch):
            batch = request.texts[first : first + self._batch]
            body: Json = {
                "instances": [{"content": text, "task_type": task} for text in batch],
                # Off, so an over-long text is an error and not a vector for half of it.
                "parameters": {"autoTruncate": False, "outputDimensionality": request.dimensions},
            }
            data = await post(self._http, self.name, path, body, self._detail)
            calls += 1
            try:
                results = [p["embeddings"] for p in data["predictions"]]
                if len(results) != len(batch):
                    raise ValueError(f"{len(batch)} texts sent, {len(results)} vectors returned")
                vectors += [unit_length(r["values"]) for r in results]
                tokens += sum(r["statistics"]["token_count"] for r in results)
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("bad_reply", self.name, f"unexpected shape: {exc!r}") from exc
        return EmbedReply(vectors=tuple(vectors), input_tokens=int(tokens), calls=calls)
