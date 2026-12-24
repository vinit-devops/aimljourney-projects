# Week 19: Trace an agent and explain its incidents

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A support agent answers tickets for three customers. The dashboard is green: the servers respond, and there are no errors. Yet complaints are rising. Somebody released a new prompt an hour ago, and half the answers are now wrong. Politely wrong, with status 200.

Last week it was something else. Answers took ten minutes, and nobody could say whether the model, the tool or the queue was slow. The month before, one customer's agent ran in circles and used five times its usual tokens.

You'll build what the team was missing: a trace that follows each ticket across processes, an alert on whether people were helped, and a way to get from an alert to a cause.

Two parts of the project differ in kind. The tracer, the queue and the worker processes are real. The three-hour incident day is a simulation with invented traffic, faults, times and prices, because nobody wants to wait three hours. Its spans go through the same tracer.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Tracing | Record spans whose parents are right, even in concurrent code | `tracing.py` |
| Propagation | Carry a trace through a queue into another process | `workers.py` |
| Safe telemetry | Drop or replace personal data before export | `tracing.py` |
| Outcome SLO | Alert on the speed at which an error budget is spent | `detect.py` |
| Queues | Watch the age of the oldest job, not only the length | `simulate.py` |
| Cost | Split token cost by tenant and by run | `report.py` |
| Incidents | Compare with a healthy period to find the cause | `detect.py` |

Read `tracing.py`, then `workers.py`. After that, `simulate.py`, `detect.py` and `report.py`.

## Architecture

```mermaid
flowchart LR
  subgraph web[Web process]
    tasks[Async tasks] --> send[Send to queue]
  end
  send -->|job, traceparent, baggage| queue[(Real queue)]
  queue --> w1[Worker process]
  queue --> w2[Worker process]
  tasks --> redact[Redaction]
  w1 --> redact
  w2 --> redact
  redact --> spans[(Spans)]
  sim[Simulated day<br>four faults] --> redact
  spans --> alerts{Alerts<br>queue age, burn, tokens}
  alerts --> diagnose[Compare with<br>a healthy period]
  diagnose --> person[Scripted person<br>applies a fix] --> sim
  spans --> dashboard[Text and HTML dashboard]
```

A **span** is one timed step with labels. Spans that share a trace ID form a **trace**, the story of one ticket. Each span names its parent, which turns the list into a tree.

Inside a process, a `ContextVar` remembers the current span, and each async task has its own copy. A queue carries only data, so the sender writes the context into a `traceparent` header, the format of the W3C Trace Context standard. The tenant travels in a second header, `baggage`.

## Design decisions and trade-offs

**Alert on symptoms, look for causes afterwards.** Three alerts exist: people wait too long, people aren't helped, someone's cost jumps. There's no alert for "tool errors". A tool can fail and be retried without anyone noticing, and waking a person for that wears them out.

**A target for outcomes.** The **service level objective** (SLO) says that 90% of runs should help the customer. The remaining 10% is the error budget. The **burn rate** compares spending with plan: at 3, the budget is used three times too fast. An alert needs both a 15-minute and a 5-minute window to agree. The long one shows that it matters, the short one that it's still going on.

**An allowlist for attributes.** Prompts and answers are the most useful thing to log and the most dangerous. New attributes are dropped until someone allows them. User IDs become a keyed code, so you can still group by user. The price: when you need the text of a conversation, it isn't there.

**The cause is the largest change.** `diagnose` compares the last ten minutes with a period known to be healthy. It's simple and explainable, and it names only one cause. When two faults overlap, it finds the louder one.

**A fix can be a limit.** For the endless loop, the scripted person caps the model calls. Cost recovers, and the agent still loops underneath. That belongs in the review, not in the alert.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-19-agent-observability-and-incidents
```

## Run it

```bash
uv run python -m w19_observability demo
```

The full output is in [expected/demo.txt](expected/demo.txt). It starts with a real trace through two processes:

```text
  ticket T1  [web, acme]
    chat plan  [web, acme]
    search help pages  [web, acme]
    send to queue  [web, acme]
      process T1  [worker, acme]
        chat answer  [worker, acme]
```

Now send the same jobs without headers. Two tickets become four traces, and the workers no longer know the tenant:

```bash
uv run python -m w19_observability trace --drop-headers
```

In the simulated day, look at minute 109:

```text
   109 min  alert     outcome burn: error budget burns 3.1x too fast
   109 min  cause     bad prompt: 49% bad outcomes with v8, 4% before, no errors logged
```

No span has an error. Only the outcome label shows the fault, and only the prompt version explains it.

Then see how waiting depends on load, and change the alerts:

```bash
uv run python -m w19_observability queue --workers 5
uv run python -m w19_observability incidents --burn 5
uv run python -m w19_observability incidents --burn 1 --seed 2
uv run python -m w19_observability incidents --no-response
uv run python -m w19_observability incidents --html .runs/dashboard.html
```

At 80% load, 95% of the simulated jobs start within 19 seconds. At 95% load it's 174 seconds, and at 105% the queue only grows. The last command writes a dashboard to a folder that git ignores. Open it in a browser.

## Your tasks

### 1. Choose the alert threshold

Predict how `--burn` 1, 2, 3 and 5 change the time to detect `bad prompt` and the number of false alarms. Run each one with `--seed` 1, 2 and 3.

**Done when:** you have a table of twelve runs, you've chosen a threshold, and you can say how many customers got a bad answer while you waited for certainty.

### 2. Fix the alert that heals itself

Run `incidents --no-response` and read the timeline around minute 169. The outcome alert "recovers" although nothing was fixed. So few runs finish that the short window has fewer than ten, and the burn rate returns 0. Make missing data keep the incident open.

**Done when:** that recovery is gone, a test shows it, and the default demo still recovers from all four faults.

### 3. Add an alert for cost per day

The loop alert compares each tenant with its own past. A tenant who has always been expensive never triggers it. Give each tenant a budget in dollars, and alert when the current rate would use it up before the day ends.

**Done when:** a test shows an expensive but steady tenant raising your new alert and not the old one.

### 4. Create a fault of your own

Add a fifth fault to `simulate.py`, such as a search tool that returns empty results without an error. Predict which alert notices it and what `diagnose` will say. Then extend `diagnose` so that it names the right cause.

**Done when:** the review section lists your fault as detected, with evidence that would convince a colleague.

### 5. Break and repair propagation

In `workers.py`, start a thread with `threading.Thread` inside `handle` and open a span in it. Predict its parent in Python 3.12. Fix it with `contextvars.copy_context()`.

**Done when:** you have a test that fails without your fix and passes with it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A message loses its headers | `trace --drop-headers` | A tree with "tenant unknown" makes it visible |
| A broken `traceparent` arrives | The test with seven bad headers | A new trace starts, and the job still runs |
| An error message contains private data | The test with a PIN in an exception | Only the type of the error is exported |
| Nobody reacts to an alert | `incidents --no-response` | Nothing. The oldest job waits over an hour, and two later faults are never named |
| Few finished runs look like health | Task 2 | Nothing yet. That's your task |
| Outcomes are known late | The simulation knows them at once | Nothing. Real outcomes, such as a reopened ticket, can take days. Use early signals as well |

The simulation is kinder than reality. Faults come one at a time and stop as soon as the right fix is applied. The healthy comparison period is given, and each fix is known in advance. Read the detection times as properties of this model, not as a promise.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-19` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Keep all traces with bad outcomes and only 5% of the others. Work out how to keep the cost totals right.
- Write the review of the `bad prompt` incident: timeline, effect on customers, what would have caught it earlier, and actions with owners.
- Kill a worker process while it holds a job. Decide who notices and who runs the job again.
- Follow a trace over HTTP with FastAPI and `httpx` instead of a queue.

## Optional integrations

The [OpenTelemetry](https://opentelemetry.io/docs/languages/python/) SDK replaces `tracing.py`. It has the same ideas (tracer, span, propagator and exporter) and adds sampling, batching, metrics and exporters for many systems. The `gen_ai` attribute names here follow its conventions for generative AI, which are still in development, so names may change. Our `run.outcome` and `tenant.id` are our own.

Run a collector or Jaeger on your machine at no cost and with no data leaving it. A hosted service charges by volume and receives every attribute that you export, so test your redaction first.

## References

- [W3C Trace Context](https://www.w3.org/TR/trace-context/) and [W3C Baggage](https://www.w3.org/TR/baggage/)
- [Python `contextvars`](https://docs.python.org/3/library/contextvars.html) and [`multiprocessing`](https://docs.python.org/3/library/multiprocessing.html)
- [OpenTelemetry semantic conventions for generative AI](https://opentelemetry.io/docs/specs/semconv/gen-ai/)
- [Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/) in Google's SRE workbook
- AIMLJourney: [semantic tracing for LLM apps](https://aimljourney.com/read/w19-semantic-tracing) and [outcome SLOs for AI features](https://aimljourney.com/read/w19-outcome-slos)
