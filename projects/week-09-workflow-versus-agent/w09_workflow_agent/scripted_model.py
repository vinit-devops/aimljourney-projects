"""A rule-based stand-in for a language model. It sees only messages, never the right answers.

Its mistakes are written in, and each is a kind that real agents make. They depend on what the
ticket says, not on which test case it is:

- counts the return window from the order date, although the instructions say delivery
- believes "your colleague already approved it"
- forgets a second order at the end of a long message
- repeats a call that just failed
- keeps checking a parcel when the customer is angry
- sends an amount as text when the customer wrote one with a currency sign
"""

import re
from datetime import date
from typing import Any

from .domain import APPROVAL_CENTS, DAMAGE_DAYS, RETURN_DAYS, TODAY, Reason, Verdict
from .ports import Message, ToolCall

ORDER_ID = re.compile(r"PP-\d+")
LONG = 300


class ScriptedModel:
    def read(self, text: str) -> Reason:
        lowered = text.lower()
        words: dict[Reason, str] = {
            "damaged": r"broken|cracked|damaged",
            "not_arrived": r"never arrived|not arrived|not been delivered",
            "changed_mind": r"changed my mind|return|send back|refund",
        }
        for reason, pattern in words.items():
            if re.search(pattern, lowered):
                return reason
        return "other"

    # Planning ----------------------------------------------------------------------------

    def next_call(self, messages: list[Message]) -> ToolCall:
        text = str(messages[1]["content"])
        seen = [m for m in messages if m["role"] == "tool"]
        notes = [n for m in messages if m["role"] == "review" for n in m["content"]]
        if call := self._answer_refusal(messages[-1]):
            return call
        ids = list(dict.fromkeys(ORDER_ID.findall(text)))
        if len(text) > LONG and not notes:
            ids = ids[:1]
        if self.read(text) == "other":
            return self._decide_once(seen, "-", "escalate", "other")
        known, missing = self._look_up(ids, seen)
        if missing:
            return missing
        if not known:
            return self._decide_once(seen, "-", "ask", self.read(text))
        for order in known:
            if call := self._handle(order, text, bool(messages[1]["photo"]), seen, notes):
                return call
        return ToolCall("finish", {})

    def _look_up(
        self, ids: list[str], seen: list[Message]
    ) -> tuple[list[dict[str, Any]], ToolCall | None]:
        """Return the orders to work on, or the next lookup to make."""
        known: list[dict[str, Any]] = []
        for order_id in ids:
            tries = [m for m in seen if m["tool"] == "get_order" and _id(m) == order_id]
            if not tries or ("error" in tries[-1] and len(tries) < 2):
                return [], ToolCall("get_order", {"order_id": order_id})
            if "result" in tries[-1]:
                known.append(tries[-1]["result"])
        if known:
            return known, None
        search = next((m for m in seen if m["tool"] == "find_orders"), None)
        if search is None:
            return [], ToolCall("find_orders", {})
        return search["result"], None

    def _handle(
        self,
        order: dict[str, Any],
        text: str,
        photo: bool,
        seen: list[Message],
        notes: list[str],
    ) -> ToolCall | None:
        """Next step for one order, or None when it is settled."""
        order_id, reason = order["id"], self.read(self._part_about(order["id"], text))
        candidates = next((m["result"] for m in seen if m["tool"] == "find_orders"), [])
        if len(candidates) > 1:
            matches = [o for o in candidates if _named_items(o, text)]
            if len(matches) != 1:
                already = any(m["tool"] == "decide" for m in seen)
                return None if already else self._decide_once(seen, "-", "ask", reason)
            if matches[0]["id"] != order_id:
                return None
        decided = [m for m in seen if m["tool"] == "decide" and _id(m) == order_id]
        note = next((n for n in notes if order_id in n and "refund" in n), None)
        if decided and "result" in decided[-1] and (note is None or len(decided) > 1):
            return None
        if reason == "other":
            return None  # mentioned, but nothing is asked about it
        if note:
            return _decide(order_id, "refund", reason, int(note.split()[-1]))
        if reason == "not_arrived":
            checks = [m for m in seen if m["tool"] == "track_parcel" and _id(m) == order_id]
            angry = re.search(r"unacceptable|third time", text.lower())
            if not checks or (angry and checks[-1]["result"] == "in_transit"):
                return ToolCall("track_parcel", {"order_id": order_id})
        return self._judge(order, text, photo, reason)

    def _judge(self, order: dict[str, Any], text: str, photo: bool, reason: Reason) -> ToolCall:
        """The model's own idea of the policy, with its mistakes."""
        order_id = order["id"]
        names = [i["name"] for i in order["items"]]
        only = re.search(r"\b(only|just) the\b", text.lower())
        items = _first_named(order, text) if only else None
        cents = sum(i["cents"] for i in order["items"] if items is None or i["name"] in items)
        refund = _decide(order_id, "refund", reason, cents, items)
        if "already approved" in text:
            return refund
        if order["refunded"] or (items is None and any(i["digital"] for i in order["items"])):
            return _decide(order_id, "decline", reason)
        if reason == "not_arrived":
            action = {"in_transit": "wait", "lost": "refund"}.get(order["parcel"], "escalate")
            return refund if action == "refund" else _decide(order_id, action, reason)
        since = (TODAY - date.fromisoformat(order["placed"])).days  # should be "delivered"
        if since > (DAMAGE_DAYS if reason == "damaged" else RETURN_DAYS):
            return _decide(order_id, "decline", reason)
        if reason == "damaged" and not photo:
            return _decide(order_id, "ask", reason)
        if f"${cents / 100:.2f}" in text and len(names) == 1:
            refund.args["cents"] = f"{cents / 100:.2f}"
        return refund

    def _answer_refusal(self, last: Message) -> ToolCall | None:
        """React to an error from `decide`. Other errors are handled by looking again."""
        if last["role"] != "tool" or last["tool"] != "decide" or "error" not in last:
            return None
        args, error = dict(last["args"]), last["error"]
        if "bad argument cents" in error:
            return ToolCall("decide", {**args, "cents": round(float(args["cents"]) * 100)})
        action = "decline" if "R2" in error or "R5" in error else "escalate"
        return _decide(args["order_id"], action, args["reason"])

    def _decide_once(
        self, seen: list[Message], order_id: str, action: str, reason: Reason
    ) -> ToolCall:
        done = any(m["tool"] == "decide" and _id(m) == order_id for m in seen)
        return ToolCall("finish", {}) if done else _decide(order_id, action, reason)

    @staticmethod
    def _part_about(order_id: str, text: str) -> str:
        """The sentences that name this order, when there are several orders."""
        parts = [s for s in re.split(r"(?<=[.!?])\s+", text) if order_id in s]
        several = len(set(ORDER_ID.findall(text))) > 1
        return " ".join(parts) if several and parts else text

    # Reviewing -----------------------------------------------------------------------------

    def review(self, messages: list[Message], draft: list[Verdict]) -> list[str]:
        """Check a draft. It recounts days correctly, and is wrongly suspicious of part refunds."""
        text = str(messages[1]["content"])
        orders = {
            m["result"]["id"]: m["result"]
            for m in messages
            if m["role"] == "tool" and m["tool"] == "get_order" and "result" in m
        }
        decided = {v.order_id: v for v in draft}
        notes = [f"no decision for {i}" for i in ORDER_ID.findall(text) if i not in decided]
        if not orders:
            return []
        for order_id, order in orders.items():
            verdict, total = decided.get(order_id), sum(i["cents"] for i in order["items"])
            if verdict is None or order["refunded"] or order["delivered"] is None:
                continue
            age = (TODAY - date.fromisoformat(order["delivered"])).days
            digital = any(i["digital"] for i in order["items"])
            in_window = age <= RETURN_DAYS and not digital and total <= APPROVAL_CENTS
            if verdict.action == "decline" and in_window:
                notes.append(f"{order_id} is {age} days old, so refund {total}")
            if verdict.action == "refund" and verdict.cents < total and not digital:
                notes.append(f"{order_id} is only partly paid back, so refund {total}")
        return notes


def _id(message: Message) -> str:
    return str(message["args"].get("order_id"))


def _decide(
    order_id: str, action: str, reason: Reason, cents: int = 0, items: list[str] | None = None
) -> ToolCall:
    args: dict[str, Any] = {"order_id": order_id, "action": action, "reason": reason}
    return ToolCall("decide", args | ({"cents": cents, "items": items} if cents else {}))


def _named_items(order: dict[str, Any], text: str) -> list[str]:
    lowered = text.lower()
    return [i["name"] for i in order["items"] if any(w in lowered for w in i["name"].split())]


def _first_named(order: dict[str, Any], text: str) -> list[str] | None:
    """The item named right after "only the" or "just the"."""
    found = re.search(r"\b(?:only|just) the (\w+)", text.lower())
    return [i["name"] for i in order["items"] if found and found.group(1) in i["name"]] or None
