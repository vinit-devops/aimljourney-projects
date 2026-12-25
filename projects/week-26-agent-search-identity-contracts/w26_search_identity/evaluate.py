"""Build the whole system from the fixture, then measure retrieval and look for leaks."""

import json
from dataclasses import dataclass
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict

from .agent import Agent, AzureStyleSearch, FilterBuilder
from .identity import AGENT_API, SEARCH_AUDIENCE, IdentityProvider, made_up_id
from .odata import Document, build_filter
from .service import Index, create_app

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str
    text: str
    expected: str


@dataclass
class World:
    documents: list[Document]
    users: dict[str, list[str]]  # user name to group ids
    questions: list[Question]
    provider: IdentityProvider

    def token(self, user: str, **claims: object) -> str:
        body = {"scp": "Docs.Ask", "groups": self.users[user]} | claims
        return self.provider.issue(AGENT_API, user, **body)

    def may_read(self, user: str, document_id: str) -> bool:
        """Read straight from the fixture, so it can't share a mistake with the filter code."""
        document = next(d for d in self.documents if d["id"] == document_id)
        groups = document["group_ids"]
        return isinstance(groups, list) and bool(set(groups) & set(self.users[user]))

    def agent(self, make_filter: FilterBuilder = build_filter, mode: str = "preFilter") -> Agent:
        expected = self.provider.expected(SEARCH_AUDIENCE)
        app = create_app(Index(self.documents), "handbook", expected, self.provider.now)
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://search.example.com"
        )
        port = AzureStyleSearch(client, self.provider, make_filter=make_filter, mode=mode)
        return Agent(self.provider, port)


def load_world(path: Path = FIXTURES / "handbook.json") -> World:
    data = json.loads(path.read_text())
    documents = [
        d | {"group_ids": [made_up_id(g) for g in d["group_ids"]]} for d in data["documents"]
    ]
    users = {name: [made_up_id(g) for g in groups] for name, groups in data["users"].items()}
    questions = [Question.model_validate(q) for q in data["questions"]]
    return World(documents, users, questions, IdentityProvider())


@dataclass(frozen=True)
class Report:
    found: int
    asked: int
    leaks: int
    returned: int
    misses: tuple[str, ...]


async def evaluate(world: World, mode: str = "preFilter") -> Report:
    """Each user asks their own questions. Then everybody asks everything, to look for leaks."""
    agent = world.agent(mode=mode)
    misses, returned = [], 0
    for q in world.questions:
        hits = await agent.ask(world.token(q.user), q.text)
        returned += len(hits)
        if q.expected not in [h.id for h in hits]:
            misses.append(f"{q.user}: {q.text}")
    leaks = 0
    for user in world.users:
        for q in world.questions:
            hits = await agent.ask(world.token(user), q.text)
            leaks += sum(not world.may_read(user, h.id) for h in hits)
    asked = len(world.questions)
    return Report(asked - len(misses), asked, leaks, returned, tuple(misses))
