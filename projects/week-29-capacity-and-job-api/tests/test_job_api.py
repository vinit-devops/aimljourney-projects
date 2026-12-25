import asyncio
import math
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w29_job_api.__main__ import main
from w29_job_api.app import LOCAL_WORKER_KEY, Settings, create_app
from w29_job_api.capacity import (
    chance_of_waiting,
    in_progress,
    overload,
    resource_use,
    thresholds,
    wait_percentile,
    workers_needed,
)
from w29_job_api.contracts import JobRequest, load_plan
from w29_job_api.cursor import BadCursor, Position, seal, unseal
from w29_job_api.loadgen import closed_loop, open_loop
from w29_job_api.simulate import simulate
from w29_job_api.store import JobStore, KeyReused, Limits, LostLease, QueueFull

SECRET = b"test-secret"
REQUEST = JobRequest(kind="summarise", document="meeting.txt")


class Rig:
    """The real app and store with a clock the test moves by hand."""

    def __init__(self, limits: Limits | None = None, config: Settings | None = None) -> None:
        self.now, self.count = 1000, 0
        self.store = JobStore(":memory:", lambda: self.now, limits, self.next_id)
        self.app = create_app(self.store, config)

    def next_id(self) -> str:
        self.count += 1
        return f"job-{self.count:04d}"

    def call(self, method: str, url: str, **options) -> httpx.Response:
        async def go() -> httpx.Response:
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://jobs.test") as http:
                return await http.request(method, url, **options)

        return asyncio.run(go())

    def submit(self, key: str, tenant: str = "acme", **body) -> httpx.Response:
        headers = {"X-API-Key": f"local-{tenant}", "Idempotency-Key": f"request-{key}"}
        payload = {"kind": "summarise", "document": "a.txt"} | body
        return self.call("POST", "/v1/jobs", json=payload, headers=headers)


def error_code(reply: httpx.Response) -> str:
    return reply.json()["error"]["code"]


def test_retrying_a_submit_creates_one_job():
    rig = Rig()
    first, second = rig.submit("1"), rig.submit("1")
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    assert second.headers["Idempotent-Replay"] == "true"
    assert rig.store.depth() == 1


def test_same_key_with_another_body_is_refused_and_keys_are_per_tenant():
    rig = Rig()
    rig.submit("1")
    assert error_code(rig.submit("1", document="b.txt")) == "key_reused"
    assert rig.submit("1", tenant="birch", document="b.txt").status_code == 202


@pytest.mark.parametrize("body", [{"kind": "delete"}, {"document": ""}, {"priority": 9}])
def test_contract_rejects_bad_bodies_with_the_shared_error_shape(body):
    reply = Rig().submit("1", **body)
    assert reply.status_code == 422
    assert error_code(reply) == "invalid_request"


def test_missing_credentials_and_other_tenants_jobs():
    rig = Rig()
    job_id = rig.submit("1").json()["id"]
    assert rig.call("GET", "/v1/jobs").status_code == 401
    assert rig.call("POST", "/v1/leases", headers={"X-API-Key": "local-acme"}).status_code == 401
    stolen = rig.call("GET", f"/v1/jobs/{job_id}", headers={"X-API-Key": "local-birch"})
    assert stolen.status_code == 404


def test_tenant_limit_is_429_and_service_limit_is_503():
    rig = Rig(Limits(queue=5, tenant_queue=4), Settings(jobs_per_second=0.5))
    for n in range(4):
        assert rig.submit(str(n)).status_code == 202
    greedy = rig.submit("greedy")
    assert (greedy.status_code, greedy.headers["Retry-After"]) == (429, "8")
    assert rig.submit("b1", tenant="birch").status_code == 202
    full = rig.submit("b2", tenant="birch")
    assert (full.status_code, error_code(full)) == (503, "service_queue_full")


def test_replay_of_accepted_work_succeeds_while_the_queue_is_full():
    rig = Rig(Limits(queue=1, tenant_queue=1))
    accepted = rig.submit("1")
    assert rig.submit("2").status_code == 429
    assert rig.submit("1").json() == accepted.json()


def test_draining_instance_refuses_new_work_but_still_answers_reads():
    config = Settings()
    rig = Rig(config=config)
    job_id = rig.submit("1").json()["id"]
    config.draining = True
    assert error_code(rig.submit("2")) == "draining"
    read = rig.call("GET", f"/v1/jobs/{job_id}", headers={"X-API-Key": "local-acme"})
    assert read.status_code == 200


def test_frozen_worker_cannot_overwrite_the_new_lease_holder():
    rig = Rig(Limits(lease_ms=1000))
    rig.submit("1")
    old = rig.store.lease()
    rig.now += 1000
    new = rig.store.lease()
    assert old and new
    assert (old.fence, new.fence) == (1, 2)
    headers = {"X-Worker-Key": LOCAL_WORKER_KEY}
    url = f"/v1/jobs/{old.job.id}/complete"
    late = rig.call("POST", url, json={"fence": 1, "result": "stale"}, headers=headers)
    assert (late.status_code, error_code(late)) == (409, "lost_lease")
    good = rig.call("POST", url, json={"fence": 2, "result": "fresh"}, headers=headers)
    assert good.status_code == 204
    job = rig.store.get("acme", old.job.id)
    assert job and job.result == "fresh"


def test_heartbeat_keeps_a_live_lease_and_cannot_revive_a_dead_one():
    rig = Rig(Limits(lease_ms=1000))
    rig.submit("1")
    lease = rig.store.lease()
    assert lease
    rig.now += 900
    assert rig.store.heartbeat(lease.job.id, lease.fence) == rig.now + 1000
    rig.now += 900
    assert rig.store.lease() is None
    rig.now += 100
    with pytest.raises(LostLease):
        rig.store.heartbeat(lease.job.id, lease.fence)


def test_job_that_keeps_losing_its_worker_ends_as_failed():
    rig = Rig(Limits(lease_ms=1000, max_attempts=2))
    job_id = rig.submit("1").json()["id"]
    for _ in range(2):
        assert rig.store.lease()
        rig.now += 1000
    assert rig.store.lease() is None
    job = rig.store.get("acme", job_id)
    assert job and job.state == "failed"


def test_jobs_and_keys_survive_a_restart(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.db", lambda: 5)
    job, _ = store.submit("acme", "request-1", REQUEST)
    store.close()
    again = JobStore(tmp_path / "jobs.db", lambda: 9)
    assert again.submit("acme", "request-1", REQUEST) == (job, False)
    with pytest.raises(KeyReused):
        again.submit("acme", "request-1", REQUEST.model_copy(update={"document": "x"}))
    again.close()


@settings(deadline=None, max_examples=60)
@given(
    before=st.lists(st.integers(0, 3), min_size=1, max_size=20),
    inserts=st.lists(st.integers(0, 2), max_size=12),
    size=st.integers(1, 5),
)
def test_cursor_pages_have_no_gaps_or_repeats_while_jobs_arrive(before, inserts, size):
    """Many jobs share a timestamp here, which is where a cursor on time alone breaks."""
    rig = Rig(Limits(queue=100, tenant_queue=100))
    for n, step in enumerate(before):
        rig.now += step
        rig.store.submit("acme", f"old-{n}", REQUEST)
    expected = [job.id for job in rig.store.page("acme", 100)]
    seen, after, arrivals = [], None, iter(inserts)
    while rows := rig.store.page("acme", size, after):
        seen += [row.id for row in rows]
        after = Position(rows[-1].created_ms, rows[-1].id)
        if (step := next(arrivals, None)) is not None:
            rig.now += step
            rig.store.submit("acme", f"new-{step}-{len(seen)}", REQUEST)
    assert seen == expected


def test_http_pages_end_without_a_cursor():
    rig = Rig()
    for n in range(5):
        rig.submit(str(n))
    key, seen, cursor = {"X-API-Key": "local-acme"}, [], ""
    while cursor is not None:
        page = rig.call("GET", f"/v1/jobs?limit=2&cursor={cursor}", headers=key).json()
        seen.append(len(page["items"]))
        cursor = page["next_cursor"]
    assert seen == [2, 2, 1]


def test_cursor_is_bound_to_its_tenant_and_filter_and_cannot_be_edited():
    sealed = seal(SECRET, "acme", "queued", Position(12, "job-1"))
    assert unseal(SECRET, "acme", "queued", sealed) == Position(12, "job-1")
    for tenant, state in (("birch", "queued"), ("acme", None)):
        with pytest.raises(BadCursor):
            unseal(SECRET, tenant, state, sealed)
    middle = len(sealed) // 2
    edited = sealed[:middle] + ("A" if sealed[middle] != "A" else "B") + sealed[middle + 1 :]
    for broken in (edited, "", "%%%", "caf\u00e9"):
        with pytest.raises(BadCursor):
            unseal(SECRET, "acme", "queued", broken)


def test_littles_law_and_worker_count():
    assert in_progress(3, 8) == 24
    assert workers_needed(2.4, 2, 0.65) == 8
    assert workers_needed(24, 2, 0.65) == 74
    assert workers_needed(6.5, 1, 0.65) == 10  # float error must not buy an extra worker


def test_waiting_formula_matches_the_one_worker_case():
    # With one worker, Erlang C reduces to the utilisation itself.
    assert chance_of_waiting(0.7, 1, 1) == pytest.approx(0.7)
    assert wait_percentile(0.7, 1, 1) == pytest.approx(math.log(0.7 / 0.05) / 0.3)
    assert wait_percentile(1.0, 1, 1) == math.inf


def test_service_gets_slow_before_it_gets_full():
    plan = load_plan()
    limits = thresholds(plan)
    assert limits.full_rate == 4
    assert 3 < limits.slow_rate < limits.full_rate
    assert wait_percentile(limits.slow_rate + 0.05, 2, 8) > plan.wait_target_seconds


def test_ten_times_the_load_moves_the_bottleneck():
    plan = load_plan()
    over = {r.name for r in plan.resources if resource_use(r, 24, plan.job_seconds) > 1}
    assert over == {"model tokens per minute", "open model streams"}
    assert all(resource_use(r, 2.4, plan.job_seconds) < 0.5 for r in plan.resources)


def test_simulation_agrees_with_the_overload_prediction():
    plan = load_plan()
    predicted = overload(plan, 6.0)
    seen = simulate(plan, 6.0, 1200)
    assert predicted
    assert seen.refused / seen.offered == pytest.approx(predicted.refused_share, abs=0.05)
    assert seen.deepest_queue == plan.queue_limit
    assert overload(plan, 4.0) is None


def test_open_loop_sees_a_stall_that_a_closed_loop_hides():
    async def run() -> tuple[int, int]:
        async def slow_first(_: int) -> int:
            await gate.wait()
            return 202

        async def release() -> None:
            await asyncio.sleep(0.15)
            gate.set()

        gate = asyncio.Event()
        _, opened = await asyncio.gather(
            release(), open_loop(slow_first, [n / 100 for n in range(10)])
        )
        gate = asyncio.Event()
        _, closed = await asyncio.gather(release(), closed_loop(slow_first, 1, 0.05))
        slow = [sum(t > 0.04 for t in r.latencies) for r in (opened, closed)]
        return slow[0], slow[1]

    # Ten requests were due during the stall. One patient user only noticed once.
    assert asyncio.run(run()) == (10, 1)


def test_service_limit_counts_every_tenant():
    store = JobStore(":memory:", lambda: 1, Limits(queue=2, tenant_queue=2))
    store.submit("acme", "a", REQUEST)
    store.submit("birch", "a", REQUEST)
    with pytest.raises(QueueFull) as caught:
        store.submit("cedar", "a", REQUEST)
    assert (caught.value.scope, caught.value.depth) == ("service", 2)


def test_command_line_refuses_nonsense(capsys):
    with pytest.raises(SystemExit):
        main(["capacity", "--rate", "0"])
    assert "above zero" in capsys.readouterr().err
