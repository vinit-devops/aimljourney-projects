"""A typed plugin interface: the analyst is one tool among others that an agent can call."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import Field

from .analyst import Analyst
from .generator import Strict
from .grounding import describe_schema


@dataclass(frozen=True)
class Caller:
    """Comes from the sign-in session. It is never part of what the model can fill in."""

    tenant: str
    user: str


@dataclass(frozen=True)
class Plugin[In: Strict, Out: Strict]:
    name: str
    description: str
    input_model: type[In]
    output_model: type[Out]
    handler: Callable[[In, Caller], Out]


class Registry:
    def __init__(self) -> None:
        self._plugins: dict[str, Plugin[Any, Any]] = {}

    def register(self, plugin: Plugin[Any, Any]) -> None:
        if plugin.name in self._plugins:
            raise ValueError(f"plugin {plugin.name!r} is already registered")
        self._plugins[plugin.name] = plugin

    def describe(self) -> list[dict[str, object]]:
        """What a model gets to see: names, descriptions and JSON Schemas of the inputs."""
        return [
            {
                "name": p.name,
                "description": p.description,
                "input_schema": p.input_model.model_json_schema(),
            }
            for p in self._plugins.values()
        ]

    def call(self, name: str, arguments: Mapping[str, object], caller: Caller) -> dict[str, object]:
        """Validate both directions. A plugin that returns the wrong shape is a bug, not data."""
        plugin = self._plugins.get(name)
        if plugin is None:
            raise LookupError(f"no plugin named {name!r}")
        result = plugin.handler(plugin.input_model.model_validate(arguments), caller)
        return plugin.output_model.model_validate(result).model_dump()


class AskInput(Strict):
    question: Annotated[str, Field(min_length=3, max_length=500)]


class AskOutput(Strict):
    sql: str
    columns: tuple[str, ...]
    rows: list[tuple[str | int | float | None, ...]]
    truncated: bool


class NoInput(Strict):
    pass


class SchemaOutput(Strict):
    text: str


def make_registry(analyst: Analyst) -> Registry:
    def ask(arguments: AskInput, caller: Caller) -> AskOutput:
        answer = analyst.ask(arguments.question, caller.tenant, caller.user)
        return AskOutput.model_validate(
            {
                "sql": answer.sql,
                "columns": answer.rows.columns,
                "rows": answer.rows.rows,
                "truncated": answer.rows.truncated,
            }
        )

    def schema(_: NoInput, __: Caller) -> SchemaOutput:
        return SchemaOutput(text=describe_schema("full"))

    registry = Registry()
    registry.register(
        Plugin("ask_shop_data", "Answer a question about the shop", AskInput, AskOutput, ask)
    )
    registry.register(
        Plugin("describe_shop_data", "List tables and columns", NoInput, SchemaOutput, schema)
    )
    return registry
