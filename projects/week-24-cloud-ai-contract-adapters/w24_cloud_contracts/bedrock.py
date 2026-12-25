"""Amazon Bedrock: Converse for text and InvokeModel with Titan Text Embeddings V2.

The HTTP client must already sign requests or carry a Bedrock API key. This module only
translates.
"""

import re
from urllib.parse import quote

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
    "end_turn": "complete",
    "stop_sequence": "complete",
    "max_tokens": "length",
    "guardrail_intervened": "blocked",
    "content_filtered": "blocked",
}
_HARM: dict[str, Harm] = {
    "HATE": "hate",
    "INSULTS": "harassment",
    "SEXUAL": "sexual",
    "VIOLENCE": "dangerous",
    "MISCONDUCT": "dangerous",
}
_LEVEL: dict[str, Level] = {
    "NONE": "negligible",
    "LOW": "low",
    "MEDIUM": "medium",
    "HIGH": "high",
}
_DIMENSIONS = (256, 512, 1024)


def document_name(title: str, number: int) -> str:
    """Converse allows few characters in a name. The number keeps two titles apart."""
    cleaned = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9\s\-()\[\]]", " ", title)).strip()
    return f"{number} {cleaned}"[:200].strip()


class BedrockModel:
    name = "bedrock"
    capabilities: frozenset[Capability]

    def __init__(
        self,
        http: httpx.AsyncClient,
        model: str,
        embedding_model: str = "amazon.titan-embed-text-v2:0",
        guardrail: tuple[str, str] | None = None,
    ) -> None:
        self._http = http
        self._model = model
        self._embedding_model = embedding_model
        self._guardrail = guardrail
        found: set[Capability] = {"generate", "cite_supplied_documents", "embed"}
        if guardrail:  # ratings exist only when a guardrail is attached
            found.add("safety_ratings")
        self.capabilities = frozenset(found)

    @staticmethod
    def _detail(data: Json) -> str:
        return str(data.get("message", "no message"))

    def body(self, request: GenerateRequest) -> Json:
        messages: list[Json] = [
            {"role": m.role, "content": [{"text": m.text}]} for m in request.messages
        ]
        if isinstance(request.grounding, ManagedSearch):
            raise Unsupported(self.name, "cite_managed_search")
        if request.grounding:
            messages[-1]["content"] += [
                {
                    "document": {
                        "format": "txt",
                        "name": document_name(d.title, i),
                        "source": {"text": d.text},
                        "citations": {"enabled": True},
                    }
                }
                for i, d in enumerate(request.grounding.documents, start=1)
            ]
        body: Json = {
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": request.max_output_tokens,
                "temperature": request.temperature,
            },
        }
        if request.system:
            body["system"] = [{"text": request.system}]
        if self._guardrail:
            identifier, version = self._guardrail
            body["guardrailConfig"] = {
                "guardrailIdentifier": identifier,
                "guardrailVersion": version,
                "trace": "enabled",
            }
        return body

    async def generate(self, request: GenerateRequest) -> GenerateReply:
        path = f"/model/{quote(self._model, safe='')}/converse"
        data = await post(self._http, self.name, path, self.body(request), self._detail)
        try:
            return self._read(data, request)
        except (KeyError, TypeError, IndexError, AttributeError, ValueError) as exc:
            raise ProviderError("bad_reply", self.name, f"unexpected shape: {exc!r}") from exc

    def _read(self, data: Json, request: GenerateRequest) -> GenerateReply:
        losses: list[Loss] = []
        text, citations = self._content(data["output"]["message"]["content"], request, losses)
        reason = data["stopReason"]
        finish = _FINISH.get(reason, "other")
        if finish == "blocked" and text:
            # Bedrock puts the guardrail's canned sentence where the answer would be.
            text, citations = "", []
            why = "the guardrail's own message is not an answer, so it is dropped"
            losses.append(Loss(field="text", reason=why))
        safety = self._safety(data.get("trace", {}).get("guardrail", {}), losses)
        return GenerateReply(
            text=text,
            finish=finish,
            provider_finish=reason,
            usage=Usage(
                input_tokens=data["usage"]["inputTokens"],
                output_tokens=data["usage"]["outputTokens"],
            ),
            citations=tuple(citations),
            safety=safety,
            losses=tuple(losses),
        )

    @staticmethod
    def _content(
        blocks: list[Json], request: GenerateRequest, losses: list[Loss]
    ) -> tuple[str, list[Citation]]:
        """Citations belong to a block of text, so the span is that whole block."""
        text = ""
        found: list[Citation] = []
        grounding = request.grounding
        for block in blocks:
            if "text" in block:
                text += block["text"]
            elif "citationsContent" in block:
                start = len(text)
                text += "".join(c["text"] for c in block["citationsContent"]["content"])
                for cited in block["citationsContent"].get("citations", []):
                    title = cited.get("title", "")
                    place = cited.get("location", {}).get("documentChar", {})
                    if place and grounding and grounding.kind == "documents":
                        # Give back the caller's own title, not the cleaned-up name we sent.
                        title = grounding.documents[place["documentIndex"]].title
                    words = "".join(s["text"] for s in cited.get("sourceContent", []))
                    found.append(
                        Citation(start=start, end=len(text), title=title, quote=words or None)
                    )
                    if place:
                        reason = "the contract keeps the quote, not its position in the document"
                        loss = Loss(field="citations.source_position", reason=reason)
                        losses += [loss] if loss not in losses else []
            else:
                kinds = ", ".join(sorted(block))
                losses.append(Loss(field="content", reason=f"block skipped: {kinds}"))
        return text, found

    @staticmethod
    def _safety(guardrail: Json, losses: list[Loss]) -> Safety:
        assessments = list(guardrail.get("inputAssessment", {}).values())
        for several in guardrail.get("outputAssessments", {}).values():
            assessments += several
        ratings: list[Rating] = []
        for assessment in assessments:
            for seen in assessment.get("contentPolicy", {}).get("filters", []):
                harm = _HARM.get(seen["type"], "other")
                blocked = seen["action"] == "BLOCKED"
                level = _LEVEL.get(seen["confidence"], "low")
                ratings.append(Rating(harm=harm, level=level, blocked=blocked))
                if seen["type"] in ("VIOLENCE", "MISCONDUCT"):
                    reason = f"{seen['type']} and others share the category 'dangerous'"
                    losses.append(Loss(field="safety.harm", reason=reason))
            others = sorted(k for k in assessment if k.endswith("Policy") and k != "contentPolicy")
            losses += [Loss(field=f"safety.{k}", reason="no neutral field for it") for k in others]
        return Safety(assessed=bool(assessments), ratings=tuple(ratings))

    async def embed(self, request: EmbedRequest) -> EmbedReply:
        if request.dimensions not in _DIMENSIONS:
            raise Unsupported(self.name, f"{request.dimensions} dimensions, only {_DIMENSIONS}")
        path = f"/model/{quote(self._embedding_model, safe='')}/invoke"
        vectors: list[tuple[float, ...]] = []
        tokens = 0
        for text in request.texts:  # Titan takes one text per call
            body: Json = {"inputText": text, "dimensions": request.dimensions, "normalize": True}
            data = await post(self._http, self.name, path, body, self._detail)
            try:
                vectors.append(unit_length(data["embedding"]))
                tokens += data["inputTextTokenCount"]
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("bad_reply", self.name, f"unexpected shape: {exc!r}") from exc
        reason = "Titan has no task type, so queries and documents are embedded alike"
        return EmbedReply(
            vectors=tuple(vectors),
            input_tokens=tokens,
            calls=len(request.texts),
            losses=(Loss(field="task", reason=reason),),
        )
