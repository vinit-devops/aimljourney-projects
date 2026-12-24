import asyncio
import os

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w19_observability.__main__ import main
from w19_observability.detect import Monitor, watch
from w19_observability.report import as_html, budget, cost_by, review
from w19_observability.simulate import FAULTS, World
from w19_observability.tracing import Link, Tracer, extract, inject, tenant
from w19_observability.workers import run_tickets, tree


def simulated(minutes=180, **options):
    settings = {k: options.pop(k) for k in ("faults", "workers", "per_minute") if k in options}
    world = World(**settings)
    monitor = Monitor(world, **options)
    watch(world, monitor, minutes)
    return monitor


@pytest.fixture(scope="module")
def three_hours():
    return simulated()


def test_children_follow_their_own_task():
    spans = []
    tracer = Tracer(spans.append)

    async def job(n):
        with tenant(f"t{n}"), tracer.span(f"outer {n}"):
            await asyncio.sleep(0)
            async with asyncio.TaskGroup() as group:
                for _ in range(2):
                    group.create_task(child(n))

    async def child(n):
        with tracer.span(f"inner {n}"):
            await asyncio.sleep(0)

    async def everything():
        await asyncio.gather(*(job(n) for n in range(20)))

    asyncio.run(everything())
    outer = {s.span_id: s for s in spans if s.name.startswith("outer")}
    inner = [s for s in spans if s.name.startswith("inner")]
    assert len(inner) == 40
    for span in inner:
        parent = outer[span.parent_id]
        assert parent.name.split()[1] == span.name.split()[1]
        assert parent.attributes["tenant.id"] == span.attributes["tenant.id"]


def test_trace_crosses_a_real_queue_into_other_processes():
    spans, pids = run_tickets({"T1": "acme", "T2": "globex"})
    assert pids and os.getpid() not in pids
    assert len({s.trace_id for s in spans}) == 2
    work = {s.name: s for s in spans if s.name.startswith("process")}
    sends = {s.span_id for s in spans if s.name == "send to queue"}
    assert all(s.parent_id in sends for s in work.values())
    assert work["process T2"].attributes["tenant.id"] == "globex"


def test_dropped_headers_break_the_trace_and_lose_the_tenant():
    spans, _ = run_tickets({"T1": "acme"}, keep_headers=False)
    assert len({s.trace_id for s in spans}) == 2
    assert tree(spans)[0] == "process T1  [worker, tenant unknown]"


@given(st.integers(1, 2**128 - 1), st.integers(1, 2**64 - 1))
def test_traceparent_survives_the_round_trip(trace, span):
    link = Link(f"{trace:032x}", f"{span:016x}")
    seen = []
    with tenant("acme"), Tracer(lambda s: None).span("receive", link):
        headers = inject()
        seen.append(extract(headers))
    assert seen[0][0].trace_id == link.trace_id
    assert seen[0][0].span_id != link.span_id
    assert seen[0][1] == "acme"


@pytest.mark.parametrize(
    "header",
    [
        "",
        "hello",
        f"00-{'0' * 32}-{'a' * 16}-01",
        f"00-{'a' * 32}-{'0' * 16}-01",
        f"ff-{'a' * 32}-{'b' * 16}-01",
        f"00-{'A' * 32}-{'b' * 16}-01",
        f"00-{'a' * 32}-{'b' * 16}-01-extra",
    ],
)
def test_broken_traceparent_starts_a_new_trace(header):
    assert extract({"traceparent": header})[0] is None


def test_newer_traceparent_version_is_still_read():
    header = f"01-{'a' * 32}-{'b' * 16}-01-future"
    assert extract({"traceparent": header})[0] == Link("a" * 32, "b" * 16)


def test_sensitive_values_never_reach_the_exporter():
    spans = []
    tracer = Tracer(spans.append)
    secrets = {"gen_ai.input.messages": "my pin is 9911", "enduser.id": "ana@example.com"}
    with pytest.raises(ValueError, match="9911"):
        with tracer.span("chat", gen_ai__tool__name="mail bo@example.com") as span:
            span.attributes.update(secrets)
            raise ValueError("pin 9911 is wrong")
    text = str(spans)
    assert "9911" not in text and "@example.com" not in text
    assert spans[0].error == "ValueError"
    again = tracer.redact({"enduser.id": "ana@example.com"})
    assert again["enduser.id"] == spans[0].attributes["enduser.id"]


def test_four_faults_are_detected_explained_and_recovered(three_hours):
    causes = {i.cause: i for i in three_hours.incidents}
    assert set(causes) == set(FAULTS) and len(three_hours.incidents) == 4
    for fault, start in FAULTS.items():
        incident = causes[fault]
        assert start < incident.detected <= start + 10
        assert incident.acted is not None and incident.recovered is not None
        assert incident.detected < incident.acted < incident.recovered


def test_bad_prompt_is_found_although_nothing_reports_an_error(three_hours):
    world = three_hours.world
    during = [s for s in world.spans if s.attributes.get("gen_ai.prompt.version") == "v8"]
    assert during and not any(s.error for s in during)
    assert "no errors logged" in next(
        i.evidence for i in three_hours.incidents if i.cause == "bad prompt"
    )


def test_healthy_system_stays_quiet():
    monitor = simulated(faults={})
    assert monitor.incidents == []


def test_without_a_response_the_queue_grows_and_later_faults_are_hidden(three_hours):
    ignored = simulated(respond=False)
    assert ignored.world.oldest > 10 * max(three_hours.world.ages)
    assert any("MISSED" in line for line in review(ignored))


def test_sensitive_threshold_is_faster_and_strict_one_slower():
    faults = {"bad prompt": 30}
    found = [simulated(90, faults=faults, max_burn=b).incidents[0].detected for b in (2.0, 5.0)]
    assert found[0] < found[1]


def test_burn_rate_needs_enough_runs():
    monitor = simulated(30, faults={"bad prompt": 0}, per_minute=0.5)
    assert monitor.world.finished("run")
    assert monitor.burn_rate(5) == 0.0
    busy = simulated(30, faults={"bad prompt": 0}, respond=False)
    assert 3 < busy.burn_rate(15) < 7  # about half the runs are bad, one tenth is allowed


def test_waiting_explodes_before_the_workers_are_full():
    def worst(load):
        world = World(workers=5, per_minute=load * 5 * 60 / 13, faults={})
        for _ in range(300):
            world.minute()
        return max(world.ages)

    calm, busy, overloaded = worst(0.5), worst(0.9), worst(1.2)
    assert calm < 30 < busy < overloaded
    assert overloaded > 600


def test_costs_add_up_whichever_way_they_are_split(three_hours):
    chats = three_hours.world.finished("chat")
    tenants, runs = cost_by(chats, "tenant"), cost_by(chats, "run")
    assert set(tenants) == {"acme", "globex", "initech"}
    assert sum(tenants.values()) == pytest.approx(sum(runs.values()))
    chats[0].attributes.pop("tenant.id")
    assert cost_by(chats, "tenant")["unknown"] > 0


def test_same_seed_gives_the_same_day():
    a, b = simulated(60), simulated(60)
    assert a.world.spans == b.world.spans and a.incidents == b.incidents


def test_html_dashboard_is_escaped_and_self_contained():
    monitor = simulated(80)
    monitor.incidents[0].symptom = "<script>alert(1)</script>"
    page = as_html(monitor)
    assert "<script" not in page and "&lt;script&gt;" in page
    assert "http" not in page
    assert budget(monitor.world) in page


def test_command_line_writes_the_dashboard(tmp_path, capsys):
    target = tmp_path / "out" / "dashboard.html"
    assert main(["incidents", "--html", str(target)]) == 0
    assert target.read_text().startswith("<!doctype html>")
    assert "alerts without a matching fault: 0" in capsys.readouterr().out
    assert main(["queue", "--workers", "0"]) == 2
