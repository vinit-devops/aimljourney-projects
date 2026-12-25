import random
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w31_event_processor.__main__ import CRASH_POINTS, crash_and_recover, main, unsafe_replay
from w31_event_processor.broker import Broker
from w31_event_processor.scheduler import FairByShop, FirstCome, Job, simulate, workload
from w31_event_processor.service import Event
from w31_event_processor.system import System, storefront_events


class Stopped(BaseException):
    """Like a killed process: no handler in the code under test may catch it."""


def placed(key: str, seq: int = 1, **data) -> Event:
    fields = {"shop": "fern", "sku": "lamp", "qty": 1, "cents": 1000} | data
    return Event(id=f"{key}/{seq}", type="order.placed", key=key, seq=seq, data=fields)


def cancelled(key: str) -> Event:
    return Event(id=f"{key}/2", type="order.cancelled", key=key, seq=2)


def test_broker_keeps_order_per_key_and_redelivers_until_commit(tmp_path: Path):
    broker = Broker(tmp_path / "b.db", partitions=3)
    for n in range(6):
        broker.publish("t", f"key-{n % 2}", str(n))
    lane = broker.partition_of("key-1")
    first = [r.body for r in broker.poll("g", "t", lane) if r.key == "key-1"]
    assert first == ["1", "3", "5"]
    records = broker.poll("g", "t", lane)
    assert records == broker.poll("g", "t", lane)
    broker.commit("g", records[0])
    assert broker.poll("g", "t", lane) == records[1:]
    assert broker.poll("another group", "t", lane) == records
    assert broker.lag("g", "t") == 5


def test_saga_ends_confirmed_or_fully_undone(tmp_path: Path):
    system = System(tmp_path, stock={"lamp": 5})
    system.publish(
        [
            placed("ok"),
            placed("broke", cents=90000),
            placed("greedy", qty=6),
            placed("regret"),
            cancelled("regret"),
        ]
    )
    system.run()
    assert system.states() == {
        "ok": "confirmed",
        "broke": "cancelled",
        "greedy": "cancelled",
        "regret": "cancelled",
    }
    assert system.audit() == []
    assert system.effects()["stock"] == [("lamp", 4)]


def test_cancelling_a_confirmed_order_refunds_and_restocks(tmp_path: Path):
    system = System(tmp_path, stock={"lamp": 5})
    system.publish([placed("a", qty=2)])
    system.run()
    assert system.effects()["money"] == [("a", 1000)]
    system.publish([cancelled("a")])
    system.run()
    assert system.effects()["money"] == [("a", -1000), ("a", 1000)]
    assert system.effects()["stock"] == [("lamp", 5)]
    assert system.audit() == []


def test_replaying_the_whole_history_shuffled_changes_nothing(tmp_path: Path):
    system = System(tmp_path)
    system.publish(storefront_events(24))
    system.run()
    before = system.effects()
    assert system.replay(copies=2, seed=1) > 50
    system.run()
    assert system.effects() == before
    assert system.audit() == []


def test_without_the_protections_the_same_replay_does_damage(tmp_path: Path):
    """Keeps the test above honest: this history really can hurt."""
    line = unsafe_replay(tmp_path, copies=1, seed=31)
    assert ": 0 problems before" in line
    assert int(line.split(", ")[-1].split()[0]) > 10


@settings(deadline=None, max_examples=40)
@given(
    order=st.permutations(range(15)),
    repeats=st.lists(st.integers(0, 14), max_size=20),
    seed=st.integers(0, 1000),
)
def test_any_order_and_any_repeats_give_the_same_result(order, repeats, seed):
    events = storefront_events(12)
    assert len(events) == 15
    results = []
    for arrivals, chaos in (
        (events, None),
        ([events[i] for i in [*order, *repeats]], random.Random(seed)),
    ):
        with tempfile.TemporaryDirectory() as folder:
            # Plenty of stock, so the outcome can't depend on who asks for the last desk.
            system = System(Path(folder), stock={"lamp": 100, "desk": 100}, chaos=chaos)
            system.publish(arrivals)
            system.run()
            assert system.audit() == []
            results.append((system.states(), system.effects()["stock"]))
            system.close()
    assert results[0] == results[1]


def test_event_that_arrives_early_waits_for_the_missing_one(tmp_path: Path):
    system = System(tmp_path)
    system.publish([cancelled("a")])
    system.run()
    assert system.states() == {}
    assert system.orders.counts["parked"] == 1
    system.publish([placed("a")])
    system.run()
    assert system.states() == {"a": "cancelled"}
    assert system.audit() == []


@pytest.mark.parametrize("point", CRASH_POINTS)
def test_killed_process_recovers_without_a_second_effect(tmp_path: Path, point: str):
    line = crash_and_recover(tmp_path, point)
    assert "exit 9" in line
    assert line.endswith("audit problems: 0")
    assert ("1 repeated" in line) == (point == "payments:after_effect")


@pytest.mark.parametrize("nth", range(1, 12, 2))
def test_crash_at_many_moments_leaves_the_same_effects(tmp_path: Path, nth: int):
    (tmp_path / "clean").mkdir()
    clean = System(tmp_path / "clean")
    clean.publish(storefront_events(8))
    clean.run()
    seen = 0

    def crash(_: str) -> None:
        nonlocal seen
        seen += 1
        if seen == nth * 7:
            raise Stopped

    system = System(tmp_path, crash)
    system.publish(storefront_events(8))
    with pytest.raises(Stopped):
        system.run()
    system.close()
    again = System(tmp_path)
    again.run()
    assert again.effects() == clean.effects()


def test_transient_failure_is_retried_and_never_dead_lettered(tmp_path: Path):
    system = System(tmp_path)
    system.provider.fail_next = 4  # more than the attempts allowed for a poisoned message
    system.publish([placed("a")])
    system.run()
    assert system.states() == {"a": "confirmed"}
    assert system.dead_letters() == []


def test_poisoned_event_blocks_only_its_own_order_until_repaired(tmp_path: Path):
    system = System(tmp_path)
    good = [placed(f"good-{n}") for n in range(8)]  # some share a partition with the bad one
    system.publish([placed("bad", qty=0), cancelled("bad"), *good])
    system.run()
    assert set(system.states()) == {e.key for e in good}
    assert [letter["error"] for letter in system.dead_letters()] == ["ValidationError"]
    repaired = system.redrive(lambda e: e.model_copy(update={"data": e.data | {"qty": 1}}))
    system.run()
    assert repaired == 1
    assert system.states()["bad"] == "cancelled"  # the parked cancellation was not lost
    assert system.audit() == []


def test_unreadable_record_is_set_aside(tmp_path: Path):
    system = System(tmp_path)
    system.broker.publish("storefront", "x", "not json")
    system.publish([placed("a")])
    system.run()
    assert system.states() == {"a": "confirmed"}
    assert len(system.dead_letters()) == 1


def test_reader_never_sees_an_older_version_than_before(tmp_path: Path):
    system = System(tmp_path)
    system.publish([placed("a")])
    system.run(skip=("order-page",))
    assert system.broker.lag("order-page", "order-events") == 3
    assert system.page.read("a") == "unknown"
    assert system.page.read("a", at_least=3) == "updating"
    system.run()
    assert system.page.read("a", at_least=3) == "confirmed"
    assert system.broker.lag("order-page", "order-events") == 0


def test_fair_scheduling_protects_small_shops_and_loses_no_job():
    jobs = workload(big=200, small=20)
    first = simulate(jobs, FirstCome(), workers=4)
    fair = simulate(jobs, FairByShop(cap=3), workers=4)
    assert fair["small"][-1] < 3 < first["small"][len(first["small"]) // 2]
    assert fair["big"][-1] > first["big"][-1]  # somebody pays for it
    assert len(fair["small"] + fair["big"]) == len(jobs)


def test_returning_shop_cannot_cash_in_its_absence():
    queue = FairByShop(cap=1)
    for _ in range(10):
        queue.add(Job("busy", 0, 1))
    for _ in range(5):
        job = queue.take()
        assert job
        queue.finished(job)
    for _ in range(3):
        queue.add(Job("back", 5, 1))
    order = []
    for _ in range(4):
        job = queue.take()
        assert job
        order.append(job.shop)
        queue.finished(job)
    assert order == ["back", "busy", "back", "busy"]


def test_command_line_replay_reports_no_change(capsys):
    assert main(["replay", "--orders", "10", "--copies", "1"]) == 0
    out = capsys.readouterr().out
    assert "effects changed: False" in out
    assert "audit problems: 0" in out
    with pytest.raises(SystemExit):
        main(["replay", "--copies", "0"])
