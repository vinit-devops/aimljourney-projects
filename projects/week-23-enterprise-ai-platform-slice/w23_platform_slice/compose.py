"""The only module that knows which concrete parts make up the platform."""

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from itertools import count
from pathlib import Path

import httpx
from fastapi import FastAPI

from .api import create_app
from .gateway import ModelGateway, ScriptedModel
from .policy import RolePolicy
from .ports import Order, User
from .retrieval import Document, KeywordRetrieval
from .runtime import Platform
from .sdk import PlatformClient
from .store import SqliteStore

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def numbered(prefix: str) -> Callable[[], str]:
    """Predictable ids for the demo and the tests."""
    counter = count(1)
    return lambda: f"{prefix}-{next(counter)}"


@dataclass(frozen=True)
class Assembly:
    app: FastAPI
    store: SqliteStore

    def client(self, token: str) -> PlatformClient:
        """Talk to the real app through its real HTTP interface, without opening a port."""
        transport = httpx.ASGITransport(app=self.app)
        return PlatformClient(httpx.AsyncClient(transport=transport, base_url="http://api"), token)


def assemble(
    main_model_up: bool = True,
    backup_model_up: bool = True,
    tokens_per_tenant: int = 50_000,
    new_id: Callable[[], str] | None = None,
) -> Assembly:
    data = json.loads((FIXTURES / "world.json").read_text())
    users = {
        token: User(u["id"], u["tenant"], frozenset(u["roles"]))
        for token, u in data["users_by_token"].items()
    }
    store = SqliteStore([Order(**order) for order in data["orders"]])
    models = [ScriptedModel("main", main_model_up), ScriptedModel("backup", backup_model_up)]
    platform = Platform(
        retrieval=KeywordRetrieval([Document(**d) for d in data["documents"]]),
        gateway=ModelGateway(models, tokens_per_tenant),
        policy=RolePolicy(),
        store=store,
        new_id=new_id or numbered("run"),
    )
    return Assembly(create_app(platform, users, numbered("req")), store)


def server() -> FastAPI:
    """For uvicorn. Ids are random here, so they can't be guessed."""
    return assemble(new_id=lambda: uuid.uuid4().hex).app
