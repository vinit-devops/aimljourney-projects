"""The agent's own API. It checks its caller, searches with their rights and asks before acting."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from .identity import AGENT_API, IdentityProvider, obo_form
from .odata import build_filter
from .service import API_VERSION, embed
from .tokens import Rejected, require_role, require_scope, user_groups, validate


@dataclass(frozen=True)
class Hit:
    id: str
    title: str


@dataclass(frozen=True)
class Query:
    """What the agent wants, in its own words. Nothing in here knows about Azure."""

    text: str
    groups: tuple[str, ...]
    category: str | None = None
    limit: int = 3


class SearchPort(Protocol):
    async def search(self, query: Query, user_token: str) -> list[Hit]: ...


FilterBuilder = Callable[[tuple[str, ...], str | None], str]


@dataclass
class AzureStyleSearch:
    """The only class that knows field names, the filter language and the exchange."""

    client: httpx.AsyncClient
    provider: IdentityProvider
    index: str = "handbook"
    make_filter: FilterBuilder = build_filter
    mode: str = "preFilter"

    def body(self, query: Query) -> dict[str, object]:
        return {
            "search": query.text,
            "filter": self.make_filter(query.groups, query.category),
            "vectorQueries": [
                {
                    "kind": "vector",
                    "vector": embed(query.text),
                    "fields": "content_vector",
                    "k": 3,
                }
            ],
            "vectorFilterMode": self.mode,
            "select": "id,title",
            "top": query.limit,
        }

    async def search(self, query: Query, user_token: str) -> list[Hit]:
        exchanged = self.provider.token_endpoint(obo_form(AGENT_API, user_token))
        response = await self.client.post(
            f"/indexes/{self.index}/docs/search",
            params={"api-version": API_VERSION},
            headers={"Authorization": f"Bearer {exchanged['access_token']}"},
            json=self.body(query),
        )
        response.raise_for_status()
        return [Hit(row["id"], row["title"]) for row in response.json()["value"]]


@dataclass
class Proposal:
    tool: str
    arguments: dict[str, str]
    asked_by: str
    digest: str
    approved_by: str | None = None
    done: bool = False


def digest(tool: str, arguments: dict[str, str]) -> str:
    text = json.dumps([tool, arguments], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


@dataclass
class Agent:
    provider: IdentityProvider
    search: SearchPort
    proposals: dict[int, Proposal] = field(default_factory=dict)
    shared: list[dict[str, str]] = field(default_factory=list)

    def _claims(self, token: str) -> dict[str, object]:
        return validate(token, self.provider.expected(AGENT_API), self.provider.now)

    async def ask(self, token: str, text: str, category: str | None = None) -> list[Hit]:
        """Groups come from the checked token. They are never an argument the model can fill in."""
        claims = self._claims(token)
        require_scope(claims, "Docs.Ask")
        return await self.search.search(Query(text, tuple(user_groups(claims)), category), token)

    def rebuild_index(self, token: str) -> str:
        """For a nightly job. An app role, because no user is there to delegate anything."""
        require_role(self._claims(token), "Index.Rebuild")
        return "rebuild queued"

    def propose(self, token: str, tool: str, arguments: dict[str, str]) -> int:
        claims = self._claims(token)
        require_scope(claims, "Docs.Ask")
        if tool != "share_document":
            raise Rejected(f"unknown tool {tool}")
        number = len(self.proposals) + 1
        asker = str(claims["oid"])
        copied = dict(arguments)
        self.proposals[number] = Proposal(tool, copied, asker, digest(tool, copied))
        return number

    def approve(self, token: str, number: int, seen: str) -> None:
        """`seen` is the digest shown to the approver, so they approve what they read."""
        claims = self._claims(token)
        require_role(claims, "Share.Approve")
        proposal = self.proposals[number]
        if claims["oid"] == proposal.asked_by:
            raise Rejected("you can't approve your own request")
        if seen != proposal.digest:
            raise Rejected("the request differs from the one shown")
        proposal.approved_by = str(claims["oid"])

    def execute(self, number: int) -> None:
        p = self.proposals[number]
        if p.approved_by is None:
            raise Rejected("not approved")
        if digest(p.tool, p.arguments) != p.digest:
            raise Rejected("arguments changed after approval")
        if p.done:
            raise Rejected("already done")
        p.done = True
        self.shared.append(p.arguments)
