import asyncio
import json
import sqlite3

import httpx
import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st
from w34_event_stream.__main__ import main
from w34_event_stream.agent import run_agent
from w34_event_stream.app import Service, create_app
from w34_event_stream.client import AsgiStream, SseParser, follow
from w34_event_stream.experiments import fixed_clock, flaky, new_run, seam, slow_reader, write
from w34_event_stream.schema import (
    RunFinished,
    RunStarted,
    StepFinished,
    StepFinishedV1,
    breaking_changes,
    upcast,
)
from w34_event_stream.store import Store

AMINA = {"Authorization": "Bearer demo-amina"}
EVENTS = "/runs/run-1/events"


def finished_service() -> Service:
    service = new_run()
    asyncio.run(run_agent(service.store, service.broker, "run-1", "Refund order A-1042"))
    return service


def call(service: Service, method: str, path: str, user: str = "amina", **options):
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(create_app(service))
        headers = {"Authorization": f"Bearer demo-{user}"} | options.pop("headers", {})
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, headers=headers, **options)

    return asyncio.run(send())


# No shrinking: a reader that lost its ending waits a moment, and shrinking repeats that wait.
@settings(max_examples=25, deadline=None, phases=[Phase.explicit, Phase.generate])
@given(events=st.integers(1, 60), drop=st.integers(1, 12), queue=st.integers(1, 20))
def test_reconnecting_reader_gets_every_event_once(events, drop, queue):
    seen = asyncio.run(flaky(events, drop, queue))
    assert seen.ids == list(range(1, events + 1))


def test_joining_in_the_wrong_order_loses_or_repeats_events():
    lose, repeat, right = asyncio.run(seam(burst=5))
    assert (lose.lost, lose.repeated) == (5, 0)
    assert (repeat.lost, repeat.repeated) == (0, 5)
    assert (right.lost, right.repeated) == (0, 0)


def test_event_written_during_the_replay_is_sent_once():
    async def scenario():
        service = new_run()
        write(service, 4)
        async with AsgiStream(create_app(service), EVENTS, AMINA) as response:
            frames = response.frames()
            ids = [(await anext(frames)).id]
            write(service, 1)  # Lands in the log and in the queue while the replay is running.
            ids += [(await anext(frames)).id for _ in range(4)]
            end = service.store.append("run-1", "run.finished", RunFinished(summary="done"))
            service.broker.publish(end)
            return ids + [frame.id async for frame in frames]

    assert asyncio.run(scenario()) == [1, 2, 3, 4, 5, 6]


def test_run_created_over_http_can_be_followed_to_its_end():
    async def scenario():
        service = Service(Store(":memory:", fixed_clock))
        app = create_app(service)
        transport = httpx.ASGITransport(app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post("/runs", json={"goal": "Refund it"}, headers=AMINA)
            return await asyncio.wait_for(follow(app, created.json()["id"], "demo-amina", 2), 30)

    seen = asyncio.run(scenario())
    assert seen.ids == list(range(1, 9))
    assert seen.kinds[-1] == "run.finished"


def test_failed_run_also_ends_the_stream():
    service = new_run()
    asyncio.run(run_agent(service.store, service.broker, "run-1", "explode please"))
    seen = asyncio.run(follow(create_app(service), "run-1", "demo-amina"))
    assert seen.kinds == ["run.started", "run.failed"]
    assert seen.data[-1]["data"] == {"reason": "the order service did not answer"}


def test_reader_that_has_everything_is_told_to_stop():
    response = call(finished_service(), "GET", EVENTS, headers={"Last-Event-ID": "8"})
    assert response.status_code == 204


@pytest.mark.parametrize("cursor", ["-1", "seven", "1.5", "²", "9" * 30])
def test_malformed_last_event_id_is_refused(cursor):
    headers = {"Last-Event-ID": cursor.encode()}
    response = call(finished_service(), "GET", EVENTS, headers=headers)
    assert response.status_code == 400


@pytest.mark.parametrize("cursor", [2, 99])
def test_unfillable_gap_resets_with_a_numbered_snapshot(cursor):
    service = finished_service()
    service.store.trim("run-1", keep=2)
    response = call(service, "GET", EVENTS, headers={"Last-Event-ID": str(cursor)})
    (frame,) = SseParser().feed(response.text)
    assert (frame.event, frame.id) == ("stream.reset", 8)
    assert json.loads(frame.data) == {"status": "finished", "steps_done": 3, "last_seq": 8}


def test_gap_inside_the_kept_log_is_filled_after_a_trim():
    service = finished_service()
    service.store.trim("run-1", keep=2)
    response = call(service, "GET", EVENTS, headers={"Last-Event-ID": "6"})
    assert [f.id for f in SseParser().feed(response.text)] == [7, 8]


def test_slow_reader_is_cut_loose_and_recovers():
    result = asyncio.run(slow_reader(burst=40, queue_size=8))
    assert result.lagged == 1
    assert result.before_cut == 9
    assert result.after.ids == list(range(1, 43))


def test_slow_reader_does_not_hold_up_a_fast_one():
    service = new_run(queue_size=4)
    slow = service.broker.subscribe("run-1")
    fast = service.broker.subscribe("run-1")
    received = []
    for _ in range(10):
        write(service, 1)
        received.append(fast.queue.get_nowait().seq)
    assert received == list(range(1, 11))
    assert slow.lagged
    assert not fast.lagged
    assert slow.queue.qsize() == 4


def test_heartbeats_flow_and_hanging_up_frees_the_subscription():
    async def scenario():
        service = new_run()
        service.heartbeat = 0.01
        write(service, 1)
        async with AsgiStream(create_app(service), EVENTS, AMINA) as response:
            frames = response.frames()
            first = await anext(frames)
            beat = await asyncio.wait_for(anext(frames), 10)
            assert service.broker.readers
        return first, beat, service.broker.readers

    first, beat, readers = asyncio.run(scenario())
    assert first.id == 1
    assert beat.comment
    assert beat.id is None
    assert readers == {}


def test_revoking_access_closes_an_open_stream():
    async def scenario():
        service = new_run()
        app = create_app(service)
        service.store.share("run-1", "amina", "ben", allow=True)
        write(service, 1)
        async with AsgiStream(app, EVENTS, {"Authorization": "Bearer demo-ben"}) as response:
            frames = response.frames()
            await anext(frames)
            service.store.share("run-1", "amina", "ben", allow=False)
            write(service, 1)
            rest = [frame async for frame in frames]
        return rest, service.store.audit_rows("run-1")[-1]

    rest, last = asyncio.run(scenario())
    assert [f.event for f in rest] == ["stream.closed"]
    assert (last["actor"], last["outcome"]) == ("ben", "revoked")


def test_strangers_cannot_tell_a_private_run_from_a_missing_one():
    service = finished_service()
    private = call(service, "GET", EVENTS, user="ben")
    missing = call(service, "GET", "/runs/nope/events", user="ben")
    assert private.status_code == missing.status_code == 404
    assert private.json() == missing.json()
    assert service.store.audit_rows("run-1")[-1]["outcome"] == "denied"
    assert call(service, "GET", EVENTS, headers={"Authorization": "x"}).status_code == 401


def test_only_the_owner_can_share():
    service = finished_service()
    body = {"viewer": "ben"}
    assert call(service, "POST", "/runs/run-1/share", json=body).status_code == 204
    assert call(service, "GET", EVENTS, user="ben").status_code == 200
    again = call(service, "POST", "/runs/run-1/share", user="ben", json={"viewer": "auditor"})
    assert again.status_code == 403


def test_audit_detail_never_reaches_the_client():
    service = finished_service()
    body = call(service, "GET", EVENTS).text
    trail = call(service, "GET", "/runs/run-1/audit", user="auditor").json()
    assert "orders.get" in json.dumps(trail)
    assert "orders.get" not in body
    assert call(service, "GET", "/runs/run-1/audit").status_code == 403


def test_audit_rows_cannot_be_changed_and_outlive_a_trim():
    store = finished_service().store
    before = len(store.audit_rows("run-1"))
    store.trim("run-1", keep=0)
    assert len(store.audit_rows("run-1")) == before
    for statement in ("UPDATE audit SET actor = 'x'", "DELETE FROM audit"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.db.execute(statement)


def test_event_and_audit_row_commit_together(monkeypatch):
    store = new_run().store

    def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_audit", broken)
    with pytest.raises(OSError, match="disk full"):
        store.append("run-1", "run.started", RunStarted(goal="x"), audit={})
    assert store.events("run-1", 0) == []
    assert store.run("run-1").last_seq == 0


def test_reader_resumes_after_a_server_restart(tmp_path):
    path = tmp_path / "events.sqlite3"
    first = Service(Store(path, fixed_clock))
    first.store.create_run("run-1", "amina")
    write(first, 5)
    first.store.close()

    second = Service(Store(path, fixed_clock))
    assert second.store.fail_interrupted() == 1
    response = call(second, "GET", EVENTS, headers={"Last-Event-ID": "3"})
    frames = SseParser().feed(response.text)
    assert [f.id for f in frames] == [4, 5, 6]
    assert "server restarted" in frames[-1].data
    second.store.close()


def test_old_rows_read_as_current_and_old_clients_keep_working():
    service = new_run()
    old = {"step": 1, "text": "Order found"}
    service.store.import_raw("run-1", "step.finished", 1, old)
    service.store.append("run-1", "run.finished", RunFinished(summary="done"))
    new = SseParser().feed(call(service, "GET", EVENTS).text)[0]
    assert json.loads(new.data)["data"]["summary"] == "Order found"
    legacy = SseParser().feed(call(service, "GET", EVENTS + "?version=1").text)[0]
    assert json.loads(legacy.data) == {"version": 1, "at": fixed_clock(), "data": old}


def test_schema_check_separates_breaking_from_additive():
    assert breaking_changes(StepFinishedV1, StepFinished) == ["text was removed"]

    class WithCost(StepFinished):
        cost_cents: int = 0

    class Renumbered(StepFinished):
        step: str  # type: ignore[assignment]

    assert breaking_changes(StepFinished, WithCost) == []
    assert breaking_changes(StepFinished, Renumbered) == ["step changed type"]
    with pytest.raises(ValueError, match="newer than this server"):
        upcast("step.finished", 3, {})


def test_nothing_can_follow_the_end_of_a_run():
    with pytest.raises(ValueError, match="already ended"):
        write(finished_service(), 1)


@given(text=st.text(max_size=40), data=st.data())
def test_parser_ignores_where_the_network_cut_the_stream(text, data):
    from w34_event_stream.stream import frame

    wire = frame("step", {"text": text}, 7) + ": keep-alive\n\n" + frame("end", {}, 8)
    cuts = sorted(data.draw(st.lists(st.integers(0, len(wire)), max_size=6)))
    parser, frames = SseParser(), []
    for start, end in zip([0, *cuts], [*cuts, len(wire)], strict=True):
        frames += parser.feed(wire[start:end])
    assert [(f.id, f.event) for f in frames if not f.comment] == [(7, "step"), (8, "end")]
    assert json.loads(frames[0].data) == {"text": text}


def test_page_and_cookie_sign_in():
    service = finished_service()

    async def browse():
        transport = httpx.ASGITransport(create_app(service))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            page = await client.get("/")
            signed_in = await client.post("/session", json={"token": "demo-amina"})
            return page, signed_in, await client.get(EVENTS)

    page, signed_in, events = asyncio.run(browse())
    assert "new EventSource" in page.text
    assert "HttpOnly" in signed_in.headers["set-cookie"]
    assert "SameSite=strict" in signed_in.headers["set-cookie"]
    assert events.headers["content-type"].startswith("text/event-stream")


def test_command_line_rejects_impossible_sizes(capsys):
    assert main(["slow", "--queue", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err
