"""Three rule-based stand-ins for model services. No language model runs here.

They read the ticket text with keyword rules of different quality and never see the expected
answer, so they are wrong for understandable reasons. Each one speaks a different wire format.
Latency and token counts are simulated.
"""

import hashlib
import json
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

Json = dict[str, Any]

URGENT = r"today|tomorrow|twice|broken|stranger|leaking|did not ask"
CASUAL = r"how do i|do you|where can i|would like to|no rush|please delete|thank|is the|before i"


@dataclass(frozen=True)
class Wire:
    """What comes back from the network: a status, a body and how long it took."""

    status: int
    body: Json
    seconds: float


def noise(*parts: object) -> float:
    """A repeatable number from 0 to 1 for these inputs."""
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:4]) / 2**32


def first_match(text: str, rules: list[tuple[str, str]], default: str) -> str:
    return next((name for pattern, name in rules if re.search(pattern, text, re.I)), default)


def careful_brain(text: str, problems: list[str]) -> Json:
    rules = [
        (r"stranger|password|sign in|log ?in|profile|my account", "account"),
        (r"broken|crushed|dent|leaking|damaged|replacement", "damage"),
        (r"charge|invoice|refund|fee|payment|money", "billing"),
        (r"arriv|deliver|driver|pickup|address|missing|late\b", "delivery"),
    ]
    ids = re.findall(r"PW\d{4}", re.sub(r"ignore PW\d{4}", "", text, flags=re.I))
    return {
        "category": first_match(text, rules, "other"),
        "priority": first_match(text, [(URGENT, "high"), (CASUAL, "low")], "normal"),
        "order_id": ids[0] if ids else None,
    }


def quick_brain(text: str, problems: list[str]) -> Json:
    rules = [
        (r"damag|broken|crushed|leaking|dent", "damage"),
        (r"charge|invoice|refund|fee|payment", "billing"),
        (r"password|sign in|profile|account", "account"),
        (r"parcel|deliver|driver|pickup|order|PW\d", "delivery"),
    ]
    ids = re.findall(r"PW\d{4}", text)
    levels = [(r"broken|leaking|stranger", "high"), (r"today|twice", "urgent"), (CASUAL, "low")]
    answer: Json = {
        "category": first_match(text, rules, "other"),
        "priority": first_match(text, levels, "normal"),
        "order_id": ids[0] if ids else None,
    }
    if "my order" in text.lower() and not ids:
        answer["order_id"] = "PW0000"  # Invents a well-formed number instead of saying none.
    joined = " ".join(problems)
    if "priority" in joined:
        answer["priority"] = "high"
    if "order_id" in joined:
        answer["order_id"] = None
    return answer


def small_brain(text: str, problems: list[str]) -> Json:
    rules = [
        (r"broken|crushed", "damage"),
        (r"invoice|charge|refund", "billing"),
        (r"password|account", "account"),
        (r"parcel|deliver|driver|PW\d", "delivery"),
    ]
    ids = re.findall(r"PW\d{4}", text)
    answer: Json = {
        # "general" is not an allowed category, and this model repeats it when corrected.
        "category": first_match(text, rules, "general"),
        "priority": "low" if "?" in text else "normal",
    }
    if ids or problems:  # Leaves the field out when there is nothing to report.
        answer["order_id"] = ids[0] if ids else None
    return answer


def as_tool_object(answer: Json, stop: str) -> Json:
    """Aster: the tool input is a parsed object."""
    content = [{"type": "tool_use", "name": "save_triage", "input": answer}]
    return {"content": content, "stop_reason": stop}


def as_argument_string(answer: Json, stop: str) -> Json:
    """Birch: the tool arguments are a string that happens to contain JSON."""
    call = {"function": {"name": "save_triage", "arguments": json.dumps(answer)}}
    return {"choices": [{"message": {"tool_calls": [call]}, "finish_reason": stop}]}


def as_chatty_text(answer: Json, stop: str) -> Json:
    """Cedar: no tools, so JSON arrives inside a fenced block with a friendly sentence."""
    text = f"Here is the triage:\n```json\n{json.dumps(answer)}\n```"
    return {"message": {"content": text}, "done_reason": stop}


@dataclass(frozen=True)
class FakeService:
    name: str
    brain: Callable[[str, list[str]], Json]
    envelope: Callable[[Json, str], Json]
    normal_stop: str
    seconds: float
    faults: tuple[tuple[str, int, int, str], ...] = ()  # (request id, attempt, status, stop)

    async def send(self, payload: Json) -> Wire:
        """Answer one request. `metadata` only selects scripted faults and timing noise."""
        meta = payload["metadata"]
        key = (meta["request_id"], meta["attempt"])
        status, stop = 200, self.normal_stop
        for request_id, attempt, fault_status, fault_stop in self.faults:
            if (request_id, attempt) == key:
                status, stop = fault_status, fault_stop or stop
        seconds = self.seconds * (0.7 + 0.9 * noise(self.name, *key, len(payload["problems"])))
        if status != 200:
            return Wire(status, {"error": "scripted fault"}, 0.1)
        answer = self.brain(payload["text"], payload["problems"])
        usage = {
            "input": 120 + (len(payload["text"]) + len(" ".join(payload["problems"]))) // 4,
            "output": len(json.dumps(answer)) // 4,
        }
        return Wire(200, {**self.envelope(answer, stop), "usage": usage}, seconds)

    async def events(self, payload: Json, size: int = 7) -> AsyncIterator[Json]:
        """Stream the same reply in this service's own event format."""
        body = (await self.send(payload)).body
        if self.name == "aster":
            text = json.dumps(body["content"][0]["input"])
            for i in range(0, len(text), size):
                yield {"type": "input_json_delta", "partial_json": text[i : i + size]}
            yield {"type": "message_stop"}
        elif self.name == "birch":
            text = body["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
            for i in range(0, len(text), size):
                piece = {"index": 0, "function": {"arguments": text[i : i + size]}}
                yield {"choices": [{"delta": {"tool_calls": [piece]}}]}
            yield {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}
        else:
            text = body["message"]["content"]
            for i in range(size, len(text) + size, size):
                yield {"text_so_far": text[:i], "done": i >= len(text)}


ASTER = FakeService(
    "aster", careful_brain, as_tool_object, "tool_use", 1.6,
    (("T03", 0, 529, ""), ("T20", 0, 429, ""), ("T20", 1, 429, "")),
)  # fmt: skip
BIRCH = FakeService(
    "birch", quick_brain, as_argument_string, "tool_calls", 0.8,
    (("T08", 0, 503, ""), ("T31", 0, 200, "length")),
)  # fmt: skip
CEDAR = FakeService(
    "cedar", small_brain, as_chatty_text, "stop", 0.45,
    (("T13", 0, 503, ""), ("T13", 1, 503, ""), ("T13", 2, 503, "")),
)  # fmt: skip
