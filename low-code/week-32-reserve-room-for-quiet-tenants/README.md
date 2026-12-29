# Reserve room for quiet tenants

## The problem

A batch import fills the assistant queue before the support desk can get a reply. Claim real PostgreSQL rows under a four-slot limit and test fairness, retry limits and deadlines.

## What you will learn

- Measure starvation under arrival order.
- Fill the available slots.
- Protect the support desk during a burst.
- Drop expired work.
- Bound retries.
- Remove dispatched work from eligibility.

## Architecture

```mermaid
flowchart LR
  Q[Jobs] --> E[Deadline and retry filter]
  E --> F[FIFO snapshot]
  E --> C[Round robin claim]
  F --> D[Dispatch report]
  C --> D
```

At tick 10, workers have four slots and each task takes one tick. The [policy](db/policy.sql) filters the queue before [the claim](db/claim.sql) takes one turn per tenant. FIFO uses the same eligible jobs. Row locks let another worker skip a locked job. This run uses one worker, so it cannot prove fairness under concurrent load.

## Tools and versions

PostgreSQL 17 Alpine, PostgreSQL License. The [service definitions](../compose.yaml) pin the images by digest.

## Set up

From the repository root with Docker Compose v2, inspect the download sizes. Skip the second command if the files are already cached.

```sh
sh low-code/lab.sh setup week-32
sh low-code/lab.sh setup week-32 --download
```

## Run it

```sh
sh low-code/lab.sh check week-32
```

Read the files in `low-code/.lab/week-32-reserve-room-for-quiet-tenants/out/` before the next run replaces them. Compare the fifo and claimed columns in [dispatch.csv](expected/dispatch.csv). Jobs 7 and 8 take the slots that FIFO gave to 5 and 6.

## Experiments

Make edits in this guide's folder. Run `sh low-code/lab.sh run week-32` after an edit and restore the original before the next experiment.

### Reproduce starvation

Run the fifo fault. Find the first eligible desk request and count the bulk jobs ahead of it.

**Done when:** You can show why a full worker pool can still miss every desk request.

### Test the boundary

Run the expired fault. Compare job 2 with the reference clock in [checks.sql](db/checks.sql).

**Done when:** You can explain why a deadline equal to the start tick leaves no time to answer.

### Spend another retry

Raise retry_limit to 2. Compare the bulk IDs with the baseline.

**Done when:** You can name which fresh job lost its slot to job 1.

### Tighten the budget

Set retry_limit to 0. Look at the retries field for job 8.

**Done when:** You can distinguish a policy rejection from starvation even though both hurt desk completion.

## Failure modes

Each command injects a temporary fault. The runner compares the failures with the exact list in that fault's folder.

- `sh low-code/lab.sh break week-32 expired` tests whether no abandoned request runs.
- `sh low-code/lab.sh break week-32 fifo` tests whether both desk requests finish by their deadline.
- `sh low-code/lab.sh break week-32 retry-storm` tests whether no exhausted retry runs.

## Verify your work

Restore your edits. Compare the baseline with [the checks](expected/checks.csv), then run all faults together.

```sh
sh low-code/lab.sh check week-32
sh low-code/lab.sh break week-32
```

## What is real and what is simulated

**Real:** PostgreSQL ranks eligible rows, locks them and commits a state change.

**Simulated:** Requests and time are synthetic. Each slot finishes one job in one tick. No inference service runs.

## Cost, data and cleanup

No cloud account or paid calls. Setup uses bandwidth and local disk. Keep the fixtures synthetic. Remove the scratch copy and lab services with `sh low-code/lab.sh stop week-32`. Cached downloads remain.

## References

- [Window functions](https://www.postgresql.org/docs/17/tutorial-window.html)
- [Row locking and SKIP LOCKED](https://www.postgresql.org/docs/17/sql-select.html)
