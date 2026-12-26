# Follow one trace through a queue and explain four incidents

**Week 19: Agent observability and AI reliability**

## The problem

Users say the assistant was "bad this morning". The dashboard shows 200 OK all day. The work passes through a queue, a worker and a model, each with its own log, and nobody can follow one question from end to end.

A good result is one trace for each question, a definition of "good" based on what the user got, and a timeline that shows which of several faults hurt whom.

## What you will learn

- Carry trace context through a queue, where it is easiest to lose.
- Judge a task by its outcome, not by its status code.
- Use queue age as an early warning.
- Turn bad outcomes into a burn rate and an alert.
- Find waste that no user complains about, such as duplicate work.

## Architecture

```mermaid
flowchart LR
  P[Producer] -- message with<br/>traceparent --> Q[(Postgres<br/>queue)]
  Q --> W[Worker]
  W -- HTTP with<br/>traceparent --> M[Mock model]
  P & W & M --> S[(Spans)]
  W --> A[(Answers)]
  S & A --> R[SQL: outcomes,<br/>burn rate, timeline]
```

The header looks like `00-<trace id>-<span id>-01`. The producer stores it in the message, the worker reads it there and sends it on, and the model records whatever arrived.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Trace context stored in the message | Match logs by time | Never under load. Many tasks share the same second. |
| "Good" means right and within 20 seconds | "Good" means no error | The answer cannot be checked, even on a sample. |
| Alert on burn rate | Alert on every failure | A service so important that one failure needs a person. |
| Spans in a table | A tracing system such as Grafana Tempo | Real systems. A table lets you see and query every field while you learn. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [PostgreSQL](https://www.postgresql.org/docs/17/) | 17.12 | PostgreSQL License | The queue, spans and answers |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Outcomes, burn rate and timeline |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied producer, worker and mock model |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-19             # shows what would be downloaded
sh low-code/lab.sh setup week-19 --download  # downloads it, at most 230 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-19
```

The lab sends 120 questions, five seconds apart in virtual time, and injects four faults. Start with `expected/faults.csv`:

| Fault | Errors in the spans | Bad outcomes | What gives it away |
| --- | --- | --- | --- |
| slow worker | 0 of 6 | 3 | Queue age, then late answers |
| duplicate delivery | 0 of 5 | 0 | Twice the tokens: 840 for each good answer |
| silent wrong answer | 0 of 10 | 10 | Only the check on the answer |
| model errors | 6 of 6 | 6 | Everything |

The `none` row has eight late answers. They belong to tasks that waited behind the slow ones, so a fault can hurt tasks that came after it.

`expected/one_trace.csv` shows a slow task from start to finish. `expected/first_signs.csv` shows how much earlier the queue gave a warning.

| File | What it is |
| --- | --- |
| `settings.json` | Arrival rate, work time and the four faults |
| `db/tables.sql` | Queue, spans and answers |
| `producer.mjs` | Supplied producer |
| `worker.mjs` | Supplied worker |
| `stub/server.mjs` | Supplied mock model |
| `sql/report.sql` | Outcomes, SLO, timeline and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-19-trace-an-agent-incident/`, then use `sh low-code/lab.sh run week-19` to see the new results. `git checkout low-code/week-19-trace-an-agent-incident` puts the originals back.

### 1. Write the incident report

Use `timeline.csv` and `faults.csv` as if they came from production. The `fault` column is the answer key, so hide it first. For each incident write when it began, who was affected, the first signal and the likely cause.

**Done when:** your report has four incidents, and you can say which one a dashboard of errors would have missed and which one users never noticed.

### 2. Find the point where the queue never recovers

A normal task keeps the worker busy for 3.5 seconds, and a new one arrives every 5 seconds. Work out at what arrival gap the queue starts to grow without any fault. Then set `arrive_every_ms` to 3400 in `settings.json` and run the lab.

**Done when:** you can explain the numbers in the `max_queue_age_s` column for minutes before the first fault, and say why adding a retry would make this worse.

### 3. Make the alert useful

An alert that fires on one bad answer wakes people for nothing. One that waits too long is useless. In `sql/report.sql`, change `burn_rate >= 6` to 2, and then to 14.

**Done when:** you can say what each threshold catches and misses. At 2, minute 3 also alerts, for tasks still stuck behind the slow ones. At 14, neither the slow worker nor the model errors raise an alert, although half the tasks failed in minute 8.

### 4. Drop the answer check

Suppose nobody can check answers. In the `verdict` rule, delete the line that returns `wrong` and run the lab.

**Done when:** you can show what the burn rate says during the silent fault now, and describe a check that would work without knowing the right answer, such as a sample reviewed by people or a known test question sent every minute.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-19 worker-starts-a-new-trace
sh low-code/lab.sh break week-19 only-errors-count
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `worker-starts-a-new-trace` | The worker ignores the header in the message and makes a new trace id. | The checks that every trace starts at the producer and joins all three services. |
| `only-errors-count` | The report calls an answer wrong only when a span has an error. | The count of wrong answers whose spans say ok, and the missing alert. |

## Verify your work

- `sh low-code/lab.sh check week-19` ends with "all checks passed".
- You can follow one task id through three services using only its trace id.
- You can explain why the slow worker shows no errors.
- You can state the objective in one sentence, including what counts as good and over what period.

## What is real and what is simulated

**Real:** the messages in Postgres, the HTTP calls, the `traceparent` header that crosses both, and every query.

**Simulated:** time and the model. Start times, durations and token counts come from `settings.json`, so nothing here measures the speed of a real system. The model adds two numbers, which is why its answers can be checked.

One worker handles one task at a time. The burn rate looks at single minutes with 12 tasks each, which is far too few for a real alert. Production alerts combine a long and a short window.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-19
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: a real tracing screen

This route was not run when the project was tested. The same fields map to OpenTelemetry spans, which [Grafana's all-in-one image](https://github.com/grafana/docker-otel-lgtm) can receive and display. It is a separate download of several hundred megabytes and is meant for demos, not production.

## References

- [W3C Trace Context](https://www.w3.org/TR/trace-context/)
- [OpenTelemetry: context propagation](https://opentelemetry.io/docs/concepts/context-propagation/)
- [Google SRE workbook: alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)
- [PostgreSQL: SELECT and SKIP LOCKED for queues](https://www.postgresql.org/docs/17/sql-select.html)
