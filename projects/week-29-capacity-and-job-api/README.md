# Week 29: Build a job API and predict when it will fill up

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Larkfield Notes, an invented product, turns meeting recordings into summaries. A summary takes about two seconds of model time, so the web app hands the work to a queue and shows a spinner.

Last month a customer imported 4,000 recordings at once. Everyone else's spinner ran for twenty minutes. Phones timed out and sent the same request again, so some meetings were summarised twice. The job list showed rows twice as well, because new jobs kept pushing old ones onto the next page. Sales now expects ten times the traffic, and the only plan is "add servers".

You'll build the API that handles this properly, then work out on paper where it slows down and where it fills. After that you check the paper against the running code.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Async API contracts | Accept long work with a receipt, and make retries harmless | `contracts.py`, `app.py` |
| Safe pagination | Page through a growing list with a signed cursor | `cursor.py`, `store.py` |
| Leases | Lend work to a worker and get it back when the worker freezes | `store.py` |
| Backpressure | Refuse early, with the right status code and a useful hint | `app.py` |
| Capacity planning | Predict waiting and refusals from three numbers | `capacity.py` |
| Load testing | Choose between open and closed loops, and know what each hides | `loadgen.py`, `k6/jobs.js` |

Read them in this order: `contracts.py`, `store.py`, `cursor.py`, `app.py`, `capacity.py`, `simulate.py`, `loadgen.py`.

## Architecture

```mermaid
flowchart LR
  client[Client<br>API key, idempotency key] -->|POST and GET /v1/jobs| app[app.py<br>status codes, Retry-After]
  app --> store[(store.py<br>SQLite: jobs, limits, leases)]
  app --- cursor[cursor.py<br>signed page position]
  worker[Worker] -->|lease, heartbeat, complete| app
  plan[capacity.json<br>invented assumptions] --> capacity[capacity.py<br>Little's law, Erlang C]
  plan --> simulate[simulate.py<br>virtual clock]
  simulate --> store
  loadgen[loadgen.py<br>real clock] --> app
  k6[k6/jobs.js<br>optional] -.-> app
```

The rules live in the store, inside one database transaction. The HTTP layer only translates them. That is why the simulator can skip HTTP and still test the real limits.

## Design decisions and trade-offs

**A receipt instead of a long request.** `POST /v1/jobs` answers `202 Accepted` with an address to ask later. The client must poll, which costs a little traffic. If your work reliably finishes in under a second, a plain request is simpler.

**The replay check comes before the limits.** The client sends an `Idempotency-Key`, a value it invents once per piece of work. A retry of accepted work adds no load, so it gets its original receipt even when the queue is full. The same key with a different body is refused with 422.

**429 and 503 mean different things.** 429 says "you have too much queued". 503 says "we are full, it isn't you". A tenant limit at half the queue keeps one customer from filling it alone. Both carry a `Retry-After` computed from the queue's depth.

**The cursor is a place, not a number.** It holds the creation time and id of the last row you saw, signed with HMAC (a keyed hash) and bound to one tenant and filter. The cost is that nobody can jump to page 40. The signature stops editing; it doesn't hide the contents. If you filter by state while states change, a job can still leave the list between pages.

**The attempt number is the fence.** A lease is a loan with an end time. When it expires, the job is lent again with a higher number, and a result carrying the old number is refused. The work may still run twice. Only the write is protected.

**SQLite for the queue.** It gives real transactions with nothing to install. It allows one writer at a time and lives on one machine. PostgreSQL with `FOR UPDATE SKIP LOCKED`, or a managed queue, is the usual next step.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-29-capacity-and-job-api
```

## Run it

```bash
uv run python -m w29_job_api demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Sections 1 to 4 are real requests to the real app with a fake clock. Here is the list while two jobs arrive:

```text
  offset  ['job-06', 'job-05', 'job-04'] then ['job-04', 'job-03', 'job-02']
  cursor  ['job-06', 'job-05', 'job-04'] then ['job-03', 'job-02', 'job-01']
```

Section 6 compares the formulas with a simulation. Arrivals and job times are simulated, while the queue, limits and leases are the real code:

```text
   jobs/s   busy          p95 wait, s          refused    first refusal, s
                      model       sim    model     sim      model      sim
     2.40    60%        0.6       0.6       0%      0%          -        -
     3.00    75%        2.0       1.3       0%      0%          -        -
     3.60    90%        6.6       8.1       0%      0%          -        -
     6.00   100%   no limit      33.2      33%     32%         60       44
```

There are two thresholds. Above 3.24 jobs a second the service is slow: the p95 wait passes three seconds, yet nothing is refused and no error alarm fires. Above 4.00 it is full. The model isn't exact. At 3.00 it says 2.0 seconds and this one run of 30 virtual minutes gives 1.3. Near the limit, waits swing a lot from run to run.

Look at the last row again. Accepted jobs wait about 33 seconds, because a queue of 120 at four jobs a second takes 30 seconds to drain. A longer queue would refuse no fewer jobs in the long run. It would only make everybody wait longer.

Now try other loads, then send real requests:

```bash
uv run python -m w29_job_api capacity --rate 3.6 --workers 8
uv run python -m w29_job_api capacity --rate 24 --workers 74
uv run python -m w29_job_api load --rate 60 --workers 4
uv run python -m w29_job_api load --rate 130 --workers 4
uv run python -m w29_job_api load --users 8 --workers 4
```

The `load` timings are measured on your machine, so yours will differ. On one Apple laptop, the open loop at 60 a second measured a p95 queue wait of 45 ms against a predicted 44 ms. At 130 a second it refused 36 of 380 requests. The closed loop with eight users sent 294 and saw no refusals at all. It never asked for more than the workers could finish, because each user waited politely. Your real customers won't.

## Your tasks

### 1. Find the knee

Before running anything, predict the p95 wait at 3.2, 3.6 and 3.9 jobs a second with eight workers. Then run `capacity` for each, once with `--seconds 1800` and once with `--seconds 20000`.

**Done when:** you have a table of your guess, the model and both simulations, and can say why the longer run sits closer to the model.

### 2. Survive losing a worker

Add a `--failed-workers` option to `capacity` that removes workers from the plan. Report both thresholds before and after.

**Done when:** a test proves that losing one of eight workers lowers the full threshold to 3.5 jobs a second, and you can say how many workers keep today's 2.4 a second under the wait target after one failure.

### 3. Make cursors expire

Put an issue time inside the cursor and refuse one older than a day. Use the injected clock, never the system clock.

**Done when:** tests cover a fresh cursor, an expired one and one whose time was edited, and the no-gaps property test still passes.

### 4. Let people cancel

Add `POST /v1/jobs/{id}/cancel`. Decide what happens to a queued job, a running one and a finished one. A running worker should find out at its next heartbeat.

**Done when:** tests cover all three states, a cancelled job never becomes `succeeded`, and another tenant gets a 404.

### 5. Size the queue on purpose

Run `capacity --rate 6 --workers 8` with `--queue` at 20, 120 and 500. Predict the refused share and the p95 wait each time.

**Done when:** you can state the largest queue that keeps an accepted job's wait under 10 seconds, and explain why the refused share barely moves.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A retry creates a second job | Delete the replay lookup in `submit` | A unique key per tenant, checked in the same transaction |
| Jobs with equal timestamps vanish from a page | Remove `id` from the comparison in `page` | The property test uses repeated timestamps |
| A frozen worker overwrites a newer result | Remove `attempts = ?` from `finish` | The fence |
| One job crashes every worker that takes it | Lease it repeatedly without finishing | `max_attempts`, then `failed` |
| Ten times the workers, same throughput | Read the 10x row in section 5 | Nothing here can. The model's token limit is at 420%, so ask for quota first |
| The model trusts averages | Give every tenth job 20 seconds of work | Measure real durations before trusting Erlang C |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-29` also runs every command above and compares the demo with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Replace the exponential job times with a fixed two seconds, then with a few very long jobs. Compare each with the model.
- Add a webhook that fires when a job finishes, signed so the receiver can check it.
- Move the store to PostgreSQL and run several workers at once with `SKIP LOCKED`.
- Drop queued jobs whose caller has stopped waiting, and measure what that does to p95.

## Optional integrations

**k6** is a separate load-testing program. [k6/jobs.js](k6/jobs.js) sends an open-model load to the app. It is not run by this project's checks and was not run while writing it, so treat it as a starting point. Running k6 on your own machine is free. Hosted plans cost money and see your traffic.

Start the app with its simulated workers, then run k6 in a second terminal:

```bash
uv run uvicorn --factory w29_job_api.app:local_app --port 8029
k6 run -e RATE=3 k6/jobs.js
```

The app keeps its database in `.runs/`, which Git ignores. Delete that folder to start fresh. The keys in `app.py` are public examples, so don't expose this server to a network.

## References

- [HTTP semantics, RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html) for 202, 503 and `Retry-After`
- [RFC 6585](https://www.rfc-editor.org/rfc/rfc6585.html) for status 429
- [k6: open and closed models](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/)
- [SQLite row values](https://www.sqlite.org/rowvalue.html), the comparison behind the cursor query
- AIMLJourney: [safe pagination](https://aimljourney.com/read/w29-safe-pagination) and [job backpressure and leases](https://aimljourney.com/read/w29-job-backpressure-and-leases)
