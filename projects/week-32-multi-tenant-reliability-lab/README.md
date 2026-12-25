# Week 32: Break a shared assistant and see which protections hold

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented company runs one support assistant for many shops. It searches a shop's policy, looks up orders and asks a model to write the answer.

One Tuesday the model was slow for twenty seconds. The assistant was down for forty minutes. The model's dashboard was green again after the first of those minutes, so the team spent the rest looking in the wrong place. Two weeks later the largest shop imported a mailing list, and the smallest shops got timeouts for something they had no part in.

The team now has a list of things to add: retries, circuit breakers, limits, fallbacks. Nobody can say which of them would have helped. You'll reproduce both incidents, then switch protections on and off until you know.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Virtual time | Test minutes of traffic in under a second | `virtual.py` |
| Budgets, breakers, bulkheads, fair queues | Build each one and say what it's for | `protections.py` |
| Deadline propagation | Stop working for people who have left | `dependency.py` |
| Graceful degradation | Step down to a lesser, honest answer | `assistant.py` |
| Chaos experiments | State a hypothesis, inject one fault, measure recovery | `lab.py` |
| Task-success SLO | Measure what users got, not what servers returned | `lab.py` |

Read them in that order.

## Architecture

```mermaid
flowchart LR
  traffic[Three tenants<br>open-loop arrivals] --> assistant
  subgraph assistant[assistant.py]
    limits[bulkhead, breaker<br>budget, deadline] --> checks[owner and seal checks] --> ladder[ladder: full, passages, handoff]
  end
  assistant --> search[search<br>10 workers]
  assistant --> tool[order lookup<br>10 workers]
  assistant --> model[model stand-in<br>12 workers, fair queue]
  faults[Fault<br>slow, error, hang,<br>garbage, poison, mixup] -.-> search & tool & model
  assistant --> judge[lab.py<br>good, handoff, wrong, failed]
```

The assistant is ordinary `asyncio` code. Only the event loop is special: when everything is waiting, it moves its clock forward and doesn't sleep. The services, the traffic and the model are simulated.

## Design decisions and trade-offs

**A shared retry budget, not only a limit per call.** Four attempts per call sounds modest. When everything fails, it is four times the load, at the worst possible moment. The budget allows about one retry for ten successes, so it runs dry exactly when retrying stops helping.

**The deadline travels with the request.** Each call gets the smaller of its own timeout and the time the user has left. The service skips work whose caller has gone. This only works if every service in the chain honours it, which is a contract to agree on.

**Seven places per tenant at the model.** The model has 12 workers and three tenants. Giving each four would be strict isolation with idle workers most of the day. Seven lets a busy tenant borrow, and still stops it from filling everything.

**The ladder ends with a person.** Without the model, a policy question can be answered by showing the policy itself. An order question can't be answered without the order, so it goes to a human. Guessing isn't a rung.

**Fallback data is kept per tenant.** Passages remembered for bad times are stored under the tenant's name. Fallback paths are rarely exercised, which makes them a common place for leaks.

**A handoff isn't a success.** It is better than a wrong answer and still uses up the error budget. Otherwise you could meet the target by handing over everything.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-32-multi-tenant-reliability-lab
```

## Run it

```bash
uv run python -m w32_reliability demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The storm, with each number the share of good answers in ten seconds of arrivals:

```text
2. The retry storm: the model is 6 times slower from second 30 to 50
  good answers in % for each 10 seconds of arrivals
  bare        99  98  95   0   0   0   0   0   0   0   0   0
  protected   96  98  94  48  63  90  97  98  96  98 100  94
  bare       2401 model calls for 751 tasks, 980 answers nobody was waiting for
  protected  621 model calls for 751 tasks, 22 answers nobody was waiting for
```

The fault ends at second 50 and the bare version never comes back. The model is healthy and works hard, on answers whose callers gave up long ago. Meanwhile those callers send more requests. This is called a metastable failure: the system stays broken by its own effort, and only less load gets it out.

Look at the calm experiment too. The bare version gives 99% good answers and the protected one 96%, because the limits refuse some harmless peaks. Protection has a price every day, so choose limits with real traffic in front of you.

Then find out what each part is worth:

```bash
uv run python -m w32_reliability ablate --name slow-model
uv run python -m w32_reliability ablate --name tenant-burst
uv run python -m w32_reliability experiment --name index-mixup --seed 7
uv run python -m w32_reliability storm --factor 3 --seconds 20
```

`ablate` prints two views. Take away any single protection except the ladder and the slow-model result hardly moves, because the others cover for it. Add one alone to the bare version and the differences are large: the breaker reaches 77%, the budget 70% and the fair queue stays at 26%. In the tenant burst, the fair queue alone is what gives the quiet tenants 99%. Different incidents need different walls.

These numbers belong to this simulated system. The mechanisms carry over; the percentages don't.

## Your tasks

### 1. Find the tipping point

Run `storm` with `--factor` between 1.5 and 3 for 20 seconds. Predict first: the model has 12 workers at about one second each, and roughly six tasks arrive per second.

**Done when:** you know, to the nearest 0.1, where the bare version stops recovering for this seed, and have checked two other seeds. Explain the result from the arithmetic, including why seeds may disagree close to the edge.

### 2. Lower the price of calm

The protected version refuses about 3% of tasks when nothing is wrong. Change `bulkhead` in `Policy` and measure the calm and the tenant-burst experiments for 5, 7, 9 and 12.

**Done when:** you have a table with both effects, and have picked a value with a reason that mentions the quiet tenants.

### 3. Write your own experiment

Add one to `EXPERIMENTS`, for instance search hanging while the largest tenant bursts. Write the hypothesis before you run it.

**Done when:** the experiment appears in the demo, and you've noted whether the hypothesis held. If it didn't, keep the original text and add what you learned.

### 4. Add a smaller model as a rung

When the main model isn't available, ask a second one that is faster and wrong more often, say 10% of the time. Give it its own workers.

**Done when:** the slow-model experiment shows fewer handoffs, the `wrong` column shows the cost, and you can say whether you'd ship it.

### 5. Alert on the burn rate

Write a function that takes the results and returns when an alarm would start and stop. Use two windows, a long one that shows it's serious and a short one that shows it's still happening.

**Done when:** it stays silent for the calm experiment with five different seeds, and fires within 15 seconds in the slow-model one.

### 6. Protect the budget from a neighbour

The retry budget is shared by all tenants, so one tenant's failures can spend it. Give each tenant a part of it.

**Done when:** a test shows one tenant's failures leaving another's budget untouched, and the total number of retries is still limited.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Retries keep an outage alive | `experiment --name slow-model` | Budget, breaker, deadline |
| Workers answer people who left | The last lines of part 2 | Skipping expired work |
| One tenant starves the rest | `experiment --name tenant-burst` | Bulkhead and fair queue |
| A tool changes its format and the model says "status None" | `experiment --name broken-tool` | Checking the answer before using it |
| Edited passages steer the model | `experiment --name poisoned-index` | A seal made when the document was ingested |
| Another tenant's passage is shown | `experiment --name index-mixup` | The owner check after search |
| A document was malicious from the start | Seal such a passage yourself | Nothing here. Review sources, and limit what the model may do |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-32` also runs every command above and compares the demo with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Send a second copy of a slow request to another replica, and measure when that helps and when it feeds the storm.
- Use shuffle sharding: give each tenant a random pair of model pools, and count who is hurt when one pool fails.
- Shed load by importance, so a person waiting beats a nightly report.
- Run a small version of one experiment against a test environment you own, with a stop button and somebody watching.

## Optional integrations

None needed. In production you would rarely write these parts yourself. Envoy has retry budgets and circuit breaking, Kubernetes API priority and fairness uses a form of fair queueing, and gRPC carries deadlines between services. Each has its own definitions and defaults, so read them before you rely on the name.

What the lab leaves out: networks, several replicas, slow starts, autoscaling, token streaming and real language. The stand-in obeys any instruction it finds and slips on about 2% of questions, a rate I chose. The faults and the checks were written together, so the zero leaks here show that these six kinds are handled and nothing more.

## References

- [Google SRE book: addressing cascading failures](https://sre.google/sre-book/addressing-cascading-failures/)
- [Google SRE workbook: alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)
- [Amazon Builders' Library: timeouts, retries and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)
- [gRPC deadlines](https://grpc.io/docs/guides/deadlines/)
- AIMLJourney: [retry budgets](https://aimljourney.com/read/w32-retry-budgets) and [noisy neighbour isolation](https://aimljourney.com/read/w32-noisy-neighbor-isolation)
