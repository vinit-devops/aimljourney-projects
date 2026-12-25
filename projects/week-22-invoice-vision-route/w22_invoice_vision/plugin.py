"""Offer the extractor to an agent as a typed plugin: validated input, validated output."""

from collections.abc import Mapping
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from .contracts import Contract, Extraction
from .render import Document
from .router import extract

ErrorCode = Literal["bad_input", "unknown_document", "unknown_plugin"]


class PluginError(Exception):
    """A failure the caller can act on. `code` is stable; the message is for people."""

    def __init__(self, code: ErrorCode, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code = code


class Plugin(Protocol):
    name: str
    version: str
    reads_only: bool

    @property
    def input_model(self) -> type[BaseModel]: ...

    @property
    def output_model(self) -> type[BaseModel]: ...

    def run(self, request: BaseModel) -> BaseModel: ...


class ExtractRequest(Contract):
    """The caller names a document. It never sends pixels, paths or thresholds in cents."""

    document_id: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]
    verify_above: Annotated[int, Field(ge=0, description="Whole currency units")] = 500


class InvoicePlugin:
    name = "invoice.extract"
    version = "1.0.0"
    reads_only = True
    input_model = ExtractRequest
    output_model = Extraction

    def __init__(self, documents: Mapping[str, Document]) -> None:
        self._documents = documents

    def run(self, request: BaseModel) -> Extraction:
        asked = ExtractRequest.model_validate(request)
        document = self._documents.get(asked.document_id)
        if document is None:
            raise PluginError("unknown_document", asked.document_id)
        return extract(document, verify_above=asked.verify_above * 100)


class Registry:
    def __init__(self, plugins: list[Plugin]) -> None:
        self._plugins = {plugin.name: plugin for plugin in plugins}
        if len(self._plugins) != len(plugins):
            raise ValueError("two plugins share a name")

    def describe(self) -> list[dict[str, object]]:
        """What a model would be shown when it picks a tool."""
        return [
            {
                "name": p.name,
                "version": p.version,
                "reads_only": p.reads_only,
                "input_schema": p.input_model.model_json_schema(),
            }
            for p in self._plugins.values()
        ]

    def call(self, name: str, arguments: Mapping[str, object]) -> dict[str, object]:
        plugin = self._plugins.get(name)
        if plugin is None:
            raise PluginError("unknown_plugin", name)
        try:
            request = plugin.input_model.model_validate(dict(arguments))
        except ValidationError as exc:
            where = ", ".join(".".join(map(str, e["loc"])) or "input" for e in exc.errors())
            raise PluginError("bad_input", f"check {where}") from exc
        # Validate the way out too: a plugin that breaks its contract should fail here.
        return plugin.output_model.model_validate(plugin.run(request)).model_dump(mode="json")
