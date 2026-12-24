"""The one place that talks to models: budgets, fallback and a scripted stand-in model."""

import re
from collections.abc import Sequence
from typing import Protocol

from .contracts import Refund
from .ports import Draft, Passage, PlatformError, sentences


def _overlap(first: str, second: str) -> int:
    a, b = (set(re.findall(r"[a-z0-9]+", t.lower())) for t in (first, second))
    return len(a & b)


class ModelUnavailable(Exception):
    """The provider did not answer."""


class Model(Protocol):
    name: str

    async def draft(self, question: str, passages: Sequence[Passage]) -> Draft: ...
    async def propose(self, instruction: str) -> Refund | None: ...


class ScriptedModel:
    """Rule-based, not a language model. It copies the best-matching sentence.

    It makes two mistakes real models make: it can pick a sentence that shares words but not
    meaning, and it answers warranty questions "from memory" without a source.
    """

    def __init__(self, name: str, available: bool = True) -> None:
        self.name = name
        self.available = available

    def _check(self) -> None:
        if not self.available:
            raise ModelUnavailable(self.name)

    async def draft(self, question: str, passages: Sequence[Passage]) -> Draft:
        self._check()
        if "warranty" in question.lower():
            return Draft("The warranty lasts ten years.", None)
        options = [(_overlap(question, s), p, s) for p in passages for s in sentences(p.text)]
        if not options:
            return Draft("I don't know.", None)
        _, passage, sentence = max(options, key=lambda option: option[0])
        return Draft(sentence, passage.document_id)

    async def propose(self, instruction: str) -> Refund | None:
        self._check()
        order = re.search(r"\border (\d+)", instruction, re.I)
        amount = re.search(r"\b(\d+)\.(\d\d)\b", instruction)
        if not order or not amount or "refund" not in instruction.lower():
            return None
        cents = int(amount.group(1)) * 100 + int(amount.group(2))
        return Refund(order_id=order.group(1), amount_cents=cents) if cents else None


class ModelGateway:
    """Charge a tenant's token budget, then try each model in order."""

    def __init__(self, models: Sequence[Model], tokens_per_tenant: int) -> None:
        self._models = models
        self._limit = tokens_per_tenant
        self._used: dict[str, int] = {}

    def _charge(self, tenant: str, text: str) -> None:
        tokens = len(text) // 4 + 1
        if self._used.get(tenant, 0) + tokens > self._limit:
            raise PlatformError("budget_exhausted", "this tenant has used its token budget")
        self._used[tenant] = self._used.get(tenant, 0) + tokens

    async def draft(self, tenant: str, question: str, passages: Sequence[Passage]) -> Draft:
        self._charge(tenant, question + "".join(p.text for p in passages))
        for model in self._models:
            try:
                return await model.draft(question, passages)
            except ModelUnavailable:
                continue
        raise PlatformError("model_unavailable", "no model answered, try again later")

    async def propose(self, tenant: str, instruction: str) -> Refund | None:
        self._charge(tenant, instruction)
        for model in self._models:
            try:
                return await model.propose(instruction)
            except ModelUnavailable:
                continue
        raise PlatformError("model_unavailable", "no model answered, try again later")
