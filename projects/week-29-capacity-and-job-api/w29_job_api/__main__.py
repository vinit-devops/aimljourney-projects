"""Command line entry point. Run `uv run python -m w29_job_api --help`."""

import argparse
import asyncio
import sys
from collections.abc import Callable

import httpx

from .app import LOCAL_WORKER_KEY, create_app
from .capacity import (
    overload,
    resource_use,
    thresholds,
    utilisation,
    wait_percentile,
    workers_needed,
)
from .contracts import Plan, load_plan
from .loadgen import measure
from .simulate import simulate
from .store import JobStore, Limits

ACME, BIRCH = {"X-API-Key": "local-acme"}, {"X-API-Key": "local-birch"}
WORKER = {"X-Worker-Key": LOCAL_WORKER_KEY}


async def show_api() -> None:
    """Every line comes from a request to the real app. Only the clock is fake."""
    now = [1_000]
    ids = iter(range(1, 1000))
    limits = Limits(queue=8, tenant_queue=6, lease_ms=30_000)
    store = JobStore(":memory:", lambda: now[0], limits, lambda: f"job-{next(ids):02d}")
    transport = httpx.ASGITransport(app=create_app(store))
    async with httpx.AsyncClient(transport=transport, base_url="http://jobs.test") as http:

        async def submit(n: int, who: dict[str, str] = ACME, doc: str = "") -> httpx.Response:
            now[0] += 1
            return await http.post(
                "/v1/jobs",
                json={"kind": "summarise", "document": doc or f"meeting-{n}.txt"},
                headers=who | {"Idempotency-Key": f"request-{n:04d}"},
            )

        first, again = await submit(1), await submit(1)
        changed = await submit(1, doc="other.txt")
        print("1. Submitting")
        print(f"  new request                 {first.status_code}  {first.headers['location']}")
        print(f"  same key, same body         {again.status_code}  {again.headers['location']}")
        print(f"  same key, other body        {changed.status_code}  {_code(changed)}")

        for n in range(2, 7):
            await submit(n)
        print("\n2. Backpressure (6 queued per tenant, 8 in total)")
        full = await submit(7)
        print(f"  acme's 7th job              {_refusal(full)}")
        for n in (1, 2):
            await submit(n, BIRCH)
        print(f"  birch's 3rd, service full   {_refusal(await submit(3, BIRCH))}")
        print(f"  acme retries job 1          {(await submit(1)).status_code}  replay still works")

        print("\n3. A worker freezes")
        old = (await http.post("/v1/leases", headers=WORKER)).json()
        now[0] += 31_000
        while (new := (await http.post("/v1/leases", headers=WORKER)).json())["job"]["id"] != (
            old["job"]["id"]
        ):
            pass
        url = f"/v1/jobs/{old['job']['id']}/complete"
        for name, lease in (("first worker, fence", old), ("second worker, fence", new)):
            reply = await http.post(
                url, json={"fence": lease["fence"], "result": name}, headers=WORKER
            )
            print(f"  {name} {lease['fence']:<8}{reply.status_code}  {_code(reply) or 'stored'}")

        print("\n4. Two new jobs arrive between page 1 and page 2")
        page = (await http.get("/v1/jobs?limit=3", headers=ACME)).json()
        offset_first = [j.id for j in store.offset_page("acme", 3, 0)]
        for n in (11, 12):
            await submit(n)
        cursor = page["next_cursor"]
        second = (await http.get(f"/v1/jobs?limit=3&cursor={cursor}", headers=ACME)).json()
        offset_second = [j.id for j in store.offset_page("acme", 3, 3)]
        print(f"  offset  {offset_first} then {offset_second}")
        print(f"  cursor  {_ids(page)} then {_ids(second)}")
        stolen = await http.get(f"/v1/jobs?limit=3&cursor={cursor}", headers=BIRCH)
        print(f"  acme's cursor sent by birch {stolen.status_code}  {_code(stolen)}")
    store.close()


def _code(reply: httpx.Response) -> str:
    return reply.json()["error"]["code"] if reply.content else ""


def _refusal(reply: httpx.Response) -> str:
    return f"{reply.status_code}  {_code(reply)}, retry after {reply.headers['retry-after']} s"


def _ids(page: dict[str, list[dict[str, str]]]) -> list[str]:
    return [job["id"] for job in page["items"]]


def show_capacity(plan: Plan) -> None:
    limits = thresholds(plan)
    print(f"  {plan.workers} workers, {plan.job_seconds:g} s per job, queue of {plan.queue_limit}")
    print(
        f"  slow above   {limits.slow_rate:.2f}/s  p95 wait passes {plan.wait_target_seconds:g} s"
    )
    print(f"  full above   {limits.full_rate:.2f}/s  queue grows until jobs are refused")
    print(f"\n  {'Load':10}{'jobs/s':>8}{'needed':>9}", end="")
    print("".join(f"{r.name:>28}" for r in plan.resources))
    for factor in (1, 10):
        rate = plan.arrivals_per_second * factor
        need = workers_needed(rate, plan.job_seconds, plan.target_utilisation)
        use = "".join(f"{resource_use(r, rate, plan.job_seconds):>28.0%}" for r in plan.resources)
        print(f"  {f'{factor}x':10}{rate:>8g}{need:>9}{use}")


def show_comparison(plan: Plan, factors: list[float], seconds: float) -> None:
    print(f"  {'jobs/s':>7}{'busy':>7}{'p95 wait, s':>21}{'refused':>17}{'first refusal, s':>20}")
    print(f"  {'':14}{'model':>11}{'sim':>10}{'model':>9}{'sim':>8}{'model':>11}{'sim':>9}")
    for factor in factors:
        rate = plan.arrivals_per_second * factor
        seen = simulate(plan, rate, seconds)
        wait = wait_percentile(rate, plan.job_seconds, plan.workers)
        expected = overload(plan, rate)
        started = seen.first_refusal_seconds
        first = "-" if started is None else f"{started:.0f}"
        busy = min(1.0, utilisation(rate, plan.job_seconds, plan.workers))
        print(
            f"  {rate:7.2f}{busy:7.0%}{'no limit' if expected else f'{wait:.1f}':>11}"
            f"{seen.p95_wait_seconds:10.1f}{expected.refused_share if expected else 0:9.0%}"
            f"{seen.refused / seen.offered:8.0%}"
            f"{f'{expected.seconds_until_full:.0f}' if expected else '-':>11}"
            f"{first:>9}"
        )


def demo(_: argparse.Namespace) -> None:
    plan = load_plan()
    print("Larkfield job API v1: real app, in-memory database, fake clock\n")
    asyncio.run(show_api())
    print("\n5. Capacity model, from invented planning assumptions")
    show_capacity(plan)
    print("\n6. Model against the real queue code with simulated arrivals (30 virtual minutes)")
    show_comparison(plan, [0.5, 1.0, 1.25, 1.5, 2.5], 1800)


def capacity(args: argparse.Namespace) -> None:
    plan = load_plan().model_copy(
        update={
            "arrivals_per_second": args.rate,
            "workers": args.workers,
            "job_seconds": args.job_seconds,
            "queue_limit": args.queue,
        }
    )
    print("Capacity model, no traffic sent")
    show_capacity(plan)
    print(f"\nSimulated on a virtual clock for {args.seconds:g} s")
    show_comparison(plan, [1.0], args.seconds)


def load(args: argparse.Namespace) -> None:
    result = asyncio.run(
        measure(args.rate, args.workers, args.job_ms, args.seconds, args.queue, args.users)
    )
    seconds = args.job_ms / 1000
    mode = f"closed loop, {args.users} users" if args.users else f"open loop at {args.rate:g}/s"
    print(f"Measured on this machine, in process, job time simulated by sleeping ({mode})")
    print(f"  sent {result.sent}, accepted {result.accepted}, refused {result.refused}", end="")
    print(f", finished {result.finished} within the run")
    what = "request to result" if args.users else "submit latency"
    print(f"  p95 {what:18}{result.p95_submit_ms:.1f} ms")
    print(f"  p95 {'queue wait':18}{result.p95_wait_ms:.1f} ms")
    if not args.users:
        wait = wait_percentile(args.rate, seconds, args.workers) * 1000
        shown = "no limit" if wait == float("inf") else f"{wait:.1f} ms"
        print(f"  {'model p95 wait':22}{shown}", end="")
        print(f" at {utilisation(args.rate, seconds, args.workers):.0%} utilisation")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w29_job_api", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(
        name: str, run: Callable[[argparse.Namespace], None], text: str
    ) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text)
        command.set_defaults(run=run)
        return command

    add("demo", demo, "exercise the API, then compare the capacity model with a simulation")
    plan = add("capacity", capacity, "predict and simulate one load")
    plan.add_argument("--rate", type=float, default=2.4, help="jobs per second")
    plan.add_argument("--workers", type=int, default=8)
    plan.add_argument("--job-seconds", type=float, default=2.0)
    plan.add_argument("--queue", type=int, default=120)
    plan.add_argument("--seconds", type=float, default=1800, help="virtual seconds")
    real = add("load", load, "send real requests to the in-process app and time them")
    real.add_argument("--rate", type=float, default=60, help="jobs per second")
    real.add_argument("--workers", type=int, default=4)
    real.add_argument("--job-ms", type=float, default=40)
    real.add_argument("--queue", type=int, default=50)
    real.add_argument("--seconds", type=float, default=3)
    real.add_argument("--users", type=int, default=0, help="use a closed loop with this many users")
    args = parser.parse_args(argv)
    if any(isinstance(v, int | float) and v <= 0 for k, v in vars(args).items() if k != "users"):
        parser.error("numbers must be above zero")
    args.run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
