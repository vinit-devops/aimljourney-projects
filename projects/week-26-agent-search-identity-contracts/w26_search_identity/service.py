"""A local search service that answers requests shaped like Azure AI Search's documents API.

Only `search`, `filter`, `top`, `select`, `count`, `vectorQueries` and `vectorFilterMode` exist
here. Keyword scoring is a small BM25. The vectors count letter groups, which is a stand-in for an
embedding model. Both ranked lists are joined with reciprocal rank fusion.
"""

import math
import re
import zlib
from collections import Counter, defaultdict
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .odata import BadFilter, Document, compile_filter
from .tokens import Expected, Rejected, require_scope, validate

API_VERSION = "2024-07-01"
DIMENSIONS = 256
FUSION = 60  # the constant in reciprocal rank fusion


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def embed(text: str) -> list[float]:
    """Toy embedding: counts of three-letter groups. It sees 'refund' in 'refunds', no meaning."""
    vector = [0.0] * DIMENSIONS
    for word in words(text):
        padded = f" {word} "
        for i in range(len(padded) - 2):
            vector[zlib.crc32(padded[i : i + 3].encode()) % DIMENSIONS] += 1
    length = math.sqrt(sum(v * v for v in vector)) or 1
    return [v / length for v in vector]


class VectorQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["vector"] = "vector"
    vector: Annotated[list[float], Field(min_length=DIMENSIONS, max_length=DIMENSIONS)]
    fields: Literal["content_vector"] = "content_vector"
    k: Annotated[int, Field(ge=1)] = 10


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search: str = ""
    filter: str | None = None
    top: Annotated[int, Field(ge=1, le=1000)] = 50
    select: str = "id,title"
    count: bool = False
    vectorQueries: list[VectorQuery] = Field(default_factory=list)
    vectorFilterMode: Literal["preFilter", "postFilter"] = "preFilter"


class Index:
    def __init__(self, documents: list[Document]) -> None:
        self.documents = {str(d["id"]): d for d in documents}
        text = {i: f"{d['title']} {d['content']}" for i, d in self.documents.items()}
        self.terms = {i: Counter(words(t)) for i, t in text.items()}
        self.vectors = {i: embed(t) for i, t in text.items()}
        self.average = sum(sum(t.values()) for t in self.terms.values()) / len(documents)

    def keyword(self, query: str, allowed: set[str]) -> list[str]:
        scores: defaultdict[str, float] = defaultdict(float)
        for word in set(words(query)):
            holders = [i for i, t in self.terms.items() if word in t]
            rarity = math.log(1 + (len(self.terms) - len(holders) + 0.5) / (len(holders) + 0.5))
            for i in holders:
                if i in allowed:
                    count = self.terms[i][word]
                    length = sum(self.terms[i].values()) / self.average
                    scores[i] += rarity * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * length))
        return sorted(scores, key=lambda i: (-round(scores[i], 9), i))

    def nearest(self, query: VectorQuery, allowed: set[str], before: bool) -> list[str]:
        """Filtering before the search keeps k results. Filtering after may leave none."""

        def similarity(i: str) -> float:
            return round(sum(a * b for a, b in zip(query.vector, self.vectors[i], strict=True)), 9)

        pool = allowed if before else set(self.documents)
        best = sorted(pool, key=lambda i: (-similarity(i), i))[: query.k]
        return [i for i in best if i in allowed]

    def search(self, request: SearchRequest) -> dict[str, object]:
        test = compile_filter(request.filter) if request.filter else lambda _: True
        allowed = {i for i, d in self.documents.items() if test(d)}
        lists = [self.keyword(request.search, allowed)] if request.search else []
        before = request.vectorFilterMode == "preFilter"
        lists += [self.nearest(q, allowed, before) for q in request.vectorQueries]
        fused: defaultdict[str, float] = defaultdict(float)
        for ranked in lists:
            for rank, i in enumerate(ranked, 1):
                fused[i] += 1 / (FUSION + rank)
        order = sorted(fused, key=lambda i: (-fused[i], i))[: request.top]
        names = [n.strip() for n in request.select.split(",")]
        rows = [
            {"@search.score": fused[i], **{n: self.documents[i].get(n) for n in names}}
            for i in order
        ]
        response: dict[str, object] = {"value": rows}
        if request.count:
            response["@odata.count"] = len(fused)
        return response


def create_app(index: Index, name: str, expected: Expected, now: float) -> FastAPI:
    app = FastAPI()

    @app.post("/indexes/{index_name}/docs/search")
    async def search(
        index_name: str,
        request: SearchRequest,
        authorization: Annotated[str, Header()] = "",
    ) -> dict[str, object]:
        try:
            claims = validate(authorization.removeprefix("Bearer "), expected, now)
            require_scope(claims, "user_impersonation")
        except Rejected as exc:
            raise HTTPException(401, str(exc)) from exc
        if index_name != name:
            raise HTTPException(404, "no such index")
        try:
            return index.search(request)
        except BadFilter as exc:
            raise HTTPException(400, f"invalid filter: {exc}") from exc

    return app
