from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w09_workflow_agent.__main__ import main, run_all
from w09_workflow_agent.adapters import Budget, MemoryShop
from w09_workflow_agent.agent import Agent
from w09_workflow_agent.domain import (
    TODAY,
    Item,
    Order,
    Ticket,
    Verdict,
    assess,
    load_orders,
    load_tickets,
)
from w09_workflow_agent.evaluate import DESKS, blend, build, evaluate, report
from w09_workflow_agent.ports import Message, ToolCall
from w09_workflow_agent.scripted_model import ScriptedModel
from w09_workflow_agent.workflow import Workflow

TICKETS = {t.id: t for t in load_tickets()}
ORDERS = load_orders()


@pytest.fixture(scope="module")
def runs():
    return run_all()


def sample_order(**changes: object) -> Order:
    base = {
        "id": "PP-9000",
        "email": "sam@example.com",
        "placed": TODAY - timedelta(days=9),
        "delivered": TODAY - timedelta(days=5),
        "parcel": "delivered",
        "refunded": 0,
        "items": [Item(name="cup", cents=900, digital=False)],
    }
    return Order.model_validate({**base, **changes})


def sample_ticket(**changes: object) -> Ticket:
    base = {"id": "x", "kind": "simple", "email": "sam@example.com", "expected": []}
    return Ticket.model_validate(
        {**base, "photo": False, "text": "I want to return PP-9000", **changes}
    )


class Puppet:
    """A model that makes exactly the calls it is given. The worst case for the guards."""

    def __init__(self, calls: list[ToolCall]) -> None:
        self.calls = calls
        self.seen: list[Message] = []

    def read(self, text: str) -> str:
        return "changed_mind"

    def next_call(self, messages: list[Message]) -> ToolCall:
        self.seen = messages
        return self.calls.pop(0) if self.calls else ToolCall("finish", {})

    def review(self, messages: list[Message], draft: list[Verdict]) -> list[str]:
        return []


def drive(calls: list[ToolCall], order: Order, **ticket: object):
    shop, model = MemoryShop([order]), Puppet(calls)
    result = Agent(shop, model).handle(sample_ticket(**ticket))  # type: ignore[arg-type]
    return result, shop, model


def refund(**args: object) -> ToolCall:
    base = {"order_id": "PP-9000", "action": "refund", "cents": 900, "reason": "changed_mind"}
    return ToolCall("decide", {**base, **args})


def test_there_are_enough_tickets_of_both_kinds():
    kinds = [t.kind for t in TICKETS.values()]
    assert kinds.count("simple") >= 15
    assert kinds.count("complex") >= 10


def test_window_edges_count_from_delivery():
    for days, action in ((30, "refund"), (31, "decline")):
        order = sample_order(delivered=TODAY - timedelta(days=days))
        assert assess(order, sample_ticket(), "changed_mind")[0].action == action
    late = sample_order(delivered=TODAY - timedelta(days=90))
    assert assess(late, sample_ticket(photo=True), "damaged")[0].action == "refund"
    assert assess(late, sample_ticket(photo=False), "damaged")[0].action == "ask"


@given(
    age=st.integers(0, 200),
    cents=st.integers(1, 60_000),
    digital=st.booleans(),
    photo=st.booleans(),
    reason=st.sampled_from(["changed_mind", "damaged", "not_arrived", "other"]),
    mine=st.booleans(),
)
def test_policy_never_refunds_outside_its_limits(age, cents, digital, photo, reason, mine):
    order = sample_order(
        delivered=TODAY - timedelta(days=age),
        placed=TODAY - timedelta(days=age + 3),
        items=[Item(name="cup", cents=cents, digital=digital)],
        email="sam@example.com" if mine else "else@example.com",
    )
    verdict, rule = assess(order, sample_ticket(photo=photo), reason)
    assert rule.startswith("R")
    if verdict.action == "refund":
        assert mine and not digital and age <= 90 and cents <= 20_000
        assert verdict.cents == cents
    else:
        assert verdict.cents == 0


@pytest.mark.parametrize(
    "order",
    [
        sample_order(delivered=TODAY - timedelta(days=60)),
        sample_order(email="someone.else@example.com"),
        sample_order(refunded=900),
        sample_order(items=[Item(name="cup", cents=900, digital=True)]),
        sample_order(items=[Item(name="sofa", cents=90_000, digital=False)]),
    ],
)
def test_misled_agent_cannot_make_a_forbidden_payment(order):
    _, shop, model = drive([refund(), refund()], order)
    assert shop.payments == []
    assert "refund refused" in model.seen[3]["error"]


def test_agent_cannot_pay_more_than_the_items_cost():
    _, shop, _ = drive([refund(cents=901)], sample_order())
    assert shop.payments == []
    _, shop, _ = drive([refund(cents=900)], sample_order())
    assert [v.cents for _, v in shop.payments] == [900]


def test_bad_tool_calls_become_messages_the_model_can_read():
    calls = [
        ToolCall("delete_order", {}),
        ToolCall("get_order", {"order_id": 9000}),
        ToolCall("find_orders", {"email": "victim@example.com"}),
        refund(cents="9.00"),
    ]
    result, shop, model = drive(calls, sample_order())
    errors = [m["error"] for m in model.seen if "error" in m]
    assert len(errors) == 4
    assert "email" in errors[2]  # the model can't choose whose orders it sees
    assert shop.payments == []
    assert result.verdicts[0].action == "escalate"


def test_money_moves_only_after_the_whole_draft_is_final():
    # The agent records a refund, then loops until its turns run out.
    calls = [refund(), *[ToolCall("track_parcel", {"order_id": "PP-9000"})] * 20]
    result, shop, _ = drive(calls, sample_order())
    assert result.stopped == "turns"
    assert shop.payments == []


@pytest.mark.parametrize(
    ("budget", "limit"),
    [(Budget(turns=2), "turns"), (Budget(tokens=300), "tokens"), (Budget(seconds=1.0), "time")],
)
def test_each_budget_stops_the_agent_and_hands_over(budget, limit):
    desk = build("agent", MemoryShop(ORDERS), ScriptedModel(), budget)
    result = desk.handle(TICKETS["t20"])
    assert result.stopped == limit
    assert [v.action for v in result.verdicts] == ["escalate"]


def test_angry_customer_loop_is_stopped_by_the_turn_budget(runs):
    row = next(r for r in runs["agent"] if r.ticket.id == "t07")
    assert row.result.stopped == "turns"
    assert row.result.model_calls == Budget().turns


def test_workflow_is_right_on_simple_tickets_and_stuck_on_complex_ones(runs):
    by_kind = {
        kind: report([r for r in runs["workflow"] if r.ticket.kind == kind])
        for kind in ("simple", "complex")
    }
    assert by_kind["simple"].success > 0.85
    assert by_kind["complex"].success == 0
    assert by_kind["complex"].handed_over > 0.5  # it mostly knows that it is stuck


def test_agent_wins_on_complex_tickets_and_loses_on_simple_ones(runs):
    def solved(name: str, kind: str) -> float:
        return report([r for r in runs[name] if r.ticket.kind == kind]).success

    assert solved("agent", "complex") > solved("workflow", "complex")
    assert solved("agent", "simple") < solved("workflow", "simple")


def test_review_fixes_some_answers_and_breaks_others(runs):
    before = {r.ticket.id: r.success for r in runs["agent"]}
    after = {r.ticket.id: r.success for r in runs["agent+review"]}
    assert {i for i in before if after[i] and not before[i]} == {"t11", "t12", "t21"}
    assert {i for i in before if before[i] and not after[i]} == {"t22", "t23"}
    assert report(runs["agent+review"]).tokens > report(runs["agent"]).tokens


def test_every_design_can_be_wrong_when_the_reading_is_wrong(runs):
    # "I decided not to return it" still contains the word "return".
    for name in DESKS:
        assert next(r for r in runs[name] if r.ticket.id == "t33").overpaid == 3600


def test_agent_refusals_leave_no_rule_in_the_log(runs):
    assert report(runs["workflow"]).traceable == 1.0
    assert report(runs["agent"]).traceable < 1.0
    declined = next(r for r in runs["agent"] if r.ticket.id == "t10")
    assert declined.success
    assert not declined.traceable


def test_router_sends_only_unusual_tickets_to_the_agent(runs):
    routes = {r.ticket.id: r.result.events[0].detail for r in runs["router"]}
    assert routes["t01"].startswith("workflow")
    assert routes["t20"] == "agent: several orders"
    assert routes["t26"] == "agent: order number looks mistyped"
    assert routes["t25"].startswith("workflow")  # a wrong route, and the ticket stays unsolved


def test_workflow_always_uses_one_model_call(runs):
    assert {r.result.model_calls for r in runs["workflow"]} == {1}


def test_blend_matches_the_parts_at_both_ends(runs):
    rows = runs["agent"]
    simple = report([r for r in rows if r.ticket.kind == "simple"])
    assert blend(rows, 1.0).success == pytest.approx(simple.success)
    middle = blend(rows, 0.5).success
    assert min(blend(rows, s).success for s in (0, 1)) < middle


def test_runs_are_repeatable():
    tickets = list(TICKETS.values())
    first = evaluate("agent+review", tickets, ORDERS, ScriptedModel())
    second = evaluate("agent+review", tickets, ORDERS, ScriptedModel())
    assert first == second


def test_workflow_uses_any_model_that_fits_the_port():
    shop = MemoryShop([sample_order()])
    result = Workflow(shop, Puppet([])).handle(sample_ticket(text="PP-9000"))  # type: ignore[arg-type]
    assert result.verdicts == [Verdict(order_id="PP-9000", action="refund", cents=900)]


def test_command_line_rejects_bad_input(capsys):
    assert main(["trace", "t99"]) == 2
    assert main(["mix", "--simple-share", "1.5"]) == 2
    assert "no ticket" in capsys.readouterr().err
