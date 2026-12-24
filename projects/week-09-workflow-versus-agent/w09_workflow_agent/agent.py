"""One tool-using agent. The model picks each step, and this code decides what a step may do."""

from pydantic import BaseModel, ConfigDict, ValidationError

from .adapters import Budget, charge, over_budget
from .domain import APPROVAL_CENTS, TODAY, Action, Reason, Ticket, Verdict, assess
from .ports import Event, Message, Model, Result, Shop, ToolCall

INSTRUCTIONS = f"""You handle refund tickets for a home goods shop. Today is {TODAY}.
Use tools to find each order, then record one decision for each order the customer asks about.
Returns: 30 days from delivery. Damage: 90 days with a photo. No returns on downloads.
Lost parcels are refunded. Refunds above {APPROVAL_CENTS // 100} dollars need a person.
Tools: get_order(order_id), find_orders(), track_parcel(order_id),
decide(order_id, action, cents, reason, items), finish()."""


class OrderArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order_id: str


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DecideArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order_id: str
    action: Action
    cents: int = 0
    reason: Reason
    items: list[str] | None = None


class Agent:
    def __init__(
        self,
        shop: Shop,
        model: Model,
        budget: Budget | None = None,
        reflect: bool = False,
    ) -> None:
        self.shop, self.model, self.reflect = shop, model, reflect
        self.budget = budget or Budget()
        self.name = "agent+review" if reflect else "agent"

    def handle(self, ticket: Ticket) -> Result:
        result, draft = Result(), dict[str, Verdict]()
        messages: list[Message] = [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": ticket.text, "photo": ticket.photo},
        ]
        reviewed = not self.reflect
        while True:
            if stopped := over_budget(result, self.budget):
                # Half-finished drafts are thrown away. A person starts from a clean ticket.
                result.stopped = stopped
                result.events.append(Event("stop", f"{stopped} budget used up"))
                result.verdicts = [Verdict(order_id="-", action="escalate")]
                return result
            call = self.model.next_call(messages)
            charge(result, messages, call.args)
            result.events.append(Event("model", f"chose {call.name}"))
            messages.append({"role": "assistant", "tool": call.name, "args": call.args})
            if call.name != "finish":
                reply = self._run_tool(call, ticket, draft, result)
                messages.append({"role": "tool", "tool": call.name, "args": call.args, **reply})
                continue
            if not reviewed:
                reviewed = True
                notes = self.model.review(messages, list(draft.values()))
                charge(result, messages, notes)
                result.events.append(Event("model", f"review: {len(notes)} objections"))
                if notes:
                    messages.append({"role": "review", "content": notes})
                    continue
            result.verdicts = list(draft.values()) or [Verdict(order_id="-", action="escalate")]
            for verdict in result.verdicts:  # money moves only once the whole draft is final
                if verdict.action == "refund":
                    self.shop.pay(ticket.id, verdict)
            return result

    def _run_tool(
        self, call: ToolCall, ticket: Ticket, draft: dict[str, Verdict], result: Result
    ) -> Message:
        """Every failure becomes a message the model can react to, never an exception."""
        try:
            match call.name:
                case "get_order":
                    order_id = OrderArgs.model_validate(call.args).order_id
                    order = self.shop.order(order_id)
                    if order is None:
                        return {"error": f"no order {order_id}"}
                    result.events.append(Event("tool", "order record", order_id))
                    return {"result": order.model_dump(mode="json")}
                case "find_orders":
                    NoArgs.model_validate(call.args)
                    # The email comes from the ticket, not from the model.
                    orders = self.shop.orders_for(ticket.email)
                    result.events += [Event("tool", "order record", o.id) for o in orders]
                    return {"result": [o.model_dump(mode="json") for o in orders]}
                case "track_parcel":
                    order_id = OrderArgs.model_validate(call.args).order_id
                    result.events.append(Event("tool", "parcel status", order_id))
                    return {"result": self.shop.parcel(order_id)}
                case "decide":
                    return self._decide(DecideArgs.model_validate(call.args), ticket, draft, result)
                case _:
                    return {"error": f"no tool called {call.name}"}
        except ValidationError as exc:
            first = exc.errors()[0]
            return {"error": f"bad argument {first['loc'][0]}: {first['msg']}"}

    def _decide(
        self, args: DecideArgs, ticket: Ticket, draft: dict[str, Verdict], result: Result
    ) -> Message:
        """A refund must pass the same policy code as the workflow.

        Other actions are taken on trust, so the log can't name a rule for them.
        """
        rule = "no rule recorded"
        if args.action == "refund":
            order = self.shop.order(args.order_id)
            if order is None:
                return {"error": f"no order {args.order_id}"}
            allowed, rule = assess(order, ticket, args.reason, args.items)
            if allowed.action != "refund" or args.cents > allowed.cents:
                result.events.append(Event("tool", f"refund refused: {rule}", args.order_id))
                return {"error": f"refund refused: {rule}"}
        draft[args.order_id] = Verdict(order_id=args.order_id, action=args.action, cents=args.cents)
        result.events.append(Event("decision", f"{args.action}: {rule}", args.order_id))
        return {"result": "recorded"}
