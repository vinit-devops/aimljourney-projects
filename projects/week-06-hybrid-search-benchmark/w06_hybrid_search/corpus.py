"""An invented support library: 4 products x 12 problems x 3 sections, plus labelled queries."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

FIXTURES = Path(__file__).parent.parent / "fixtures"
KNOWLEDGE = json.loads((FIXTURES / "knowledge.json").read_text(encoding="utf-8"))
SECTIONS = {"symptom": "what you see", "fix": "how to fix it", "note": "good to know"}
STOP = set("a an and are at be by can do does for from how i if in is it my of on or our".split())
STOP |= set("should that the this to was what when will with you your".split())


@dataclass(frozen=True)
class Chunk:
    id: str  # product/problem#section
    text: str
    context: str  # Where the chunk sits in its document. Not part of the original text.

    @property
    def document(self) -> str:
        return self.id.partition("#")[0]


@dataclass(frozen=True)
class Query:
    kind: str
    text: str
    relevant: str


def words(text: str) -> list[str]:
    """Lower-case words. A code such as BZ-5101 stays whole and simple plurals are cut."""
    found = re.findall(r"[a-z]\w-\d+|[a-z0-9]+", text.lower())
    kept = [w for w in found if w not in STOP]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in kept]


def make_chunks() -> list[Chunk]:
    chunks: list[Chunk] = []
    for product_id, product in KNOWLEDGE["products"].items():
        for problem in KNOWLEDGE["problems"]:
            code = f"{product['prefix']}-{problem['code']}"
            for section, label in SECTIONS.items():
                chunks.append(
                    Chunk(
                        f"{product_id}/{problem['id']}#{section}",
                        problem[section].format(code=code, n=product["number"]),
                        f"{product['name']}, {problem['title']}, {label}.",
                    )
                )
    return chunks


def load_queries() -> list[Query]:
    return [Query(**q) for q in json.loads((FIXTURES / "queries.json").read_text())]


def training_queries() -> list[Query]:
    """Generated questions for the reranker. None share a document with a test query."""
    tested = {q.relevant.partition("#")[0] for q in load_queries()}
    out: list[Query] = []
    for product_id, product in KNOWLEDGE["products"].items():
        for problem in KNOWLEDGE["problems"]:
            document = f"{product_id}/{problem['id']}"
            if document in tested:
                continue
            code, name = f"{product['prefix']}-{problem['code']}", product["name"]
            out.append(Query("code", f"what is {code}", f"{document}#symptom"))
            title = problem["title"].lower()
            out.append(Query("words", f"how do i fix {title} on {name}", f"{document}#fix"))
            out.append(Query("words", f"{name} shows {title}", f"{document}#symptom"))
    return out
