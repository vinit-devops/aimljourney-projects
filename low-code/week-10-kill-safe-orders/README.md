# Finish every order after killing the worker

**Week 10: Durable agent runtime basics**

## The problem

A worker reserves stock, charges a card and confirms the order. Then it is killed: a deployment, a lost node, too little memory. If it died just after the charge, nobody knows whether the customer paid. Running the order again might charge them twice. Not running it leaves them without their mug.

A good result is a flow that any worker can continue, at any point, with one charge per order. Agents that take actions have exactly this problem.

## What you will learn

- Save progress outside the worker, one checkpoint per finished step.
- Use an idempotency key so that a repeated request is safe.
- Use a lease to replace a dead worker, and a fencing token to stop one that only looked dead.
- Save a message in the same transaction as the step it reports.
- Decide what a cancellation can still stop.

## Architecture

```mermaid
flowchart LR
  subgraph W[Workers, killed at will]
    A[reserve] --> B[charge] --> C[confirm]
  end
  subgraph P[Postgres]
    L[orders:<br/>lease and token]
    K[checkpoints]
    O[outbox]
  end
  W -- take lease --> L
  W -- save step --> K
  K --- O
  B -- request with<br/>idempotency key --> S[Card processor]
  R[Relay] -- reads --> O
  R -- may send twice --> M[Mailer:<br/>remembers message ids]
```

The promise is *at-least-once delivery with effects that are safe to repeat*. No part of the lab delivers anything exactly once. Two systems can't be updated in a single step, so there is always a moment when one knows more than the other.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Checkpoints in your own tables | A durable workflow engine such as [Temporal](https://docs.temporal.io/workflows) | Many workflows, timers and long waits. The engine still needs your steps to be idempotent. |
| Outbox table and a relay | Send the message straight from the step | Losing a message now and then is acceptable. |
| Fencing token checked in the database | Trust the lease alone | Never for writes. A paused worker does not know that its lease has run out. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [PostgreSQL](https://www.postgresql.org/docs/17/explicit-locking.html) | 17.12 | PostgreSQL License | Leases, checkpoints and the outbox |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Reconciliation and checks |
| [Node.js](https://nodejs.org/en/about) | 22 | MIT | The supplied worker, relay and outside services |

## Set up

You need Docker with Compose v2 and about 1 GB of free disk. From the repository root:

```sh
sh low-code/lab.sh setup week-10             # shows what would be downloaded
sh low-code/lab.sh setup week-10 --download
```

## Run it

```sh
sh low-code/lab.sh check week-10
```

Read `steps.txt` next to `expected/orders.csv`. Each line of `steps.txt` is one event: a worker that runs until it is killed, a cancellation, a relay that dies halfway.

| Order | What happened | Requests | Charges |
| --- | --- | --- | --- |
| O02 | Killed before the charge. Worker 2 charged it. | 1 | 1 |
| O03 | Killed after the charge, before saving it. Worker 3 asked again and got the same charge back. | 2 | 1 |
| O04 | Killed after saving. Worker 4 only had to confirm. | 1 | 1 |
| O06 | Cancelled before anyone started | 0 | 0 |
| O07 | Cancelled after the charge. A refund message was sent. | 1 | 1 |
| O08 | Its first worker froze and was replaced. The late save was refused. | 1 | 1 |

| File | What it is |
| --- | --- |
| `steps.txt` | The order of events, including every kill |
| `settings.json` | Steps, lease length, idempotency key, relay order |
| `db/schema.sql` | Tables and the three rules: take a lease, save a step, cancel |
| `sql/report.sql` | Reconciliation and checks |
| `worker.mjs`, `relay.mjs`, `stub/` | Supplied programs. Read them, but you don't need to change them. |

## Experiments

### 1. Choose the lease length

Set `lease` in `settings.json` to 100 and run `sh low-code/lab.sh run week-10`. Workers start 40 units apart, so a dead worker's orders now stay locked for longer. Compare `out/orders.csv` with `expected/orders.csv`.

**Done when:** you can say why O08 is never finished, and describe the opposite risk of a lease that is too short.

### 2. Cancel an order whose charge is in doubt

In `steps.txt`, change `worker-4 120 after-save O07` to `worker-4 120 after-charge O07`. The customer now cancels when the card has been charged but we have no record of it. Run the lab and read `out/reconciliation.csv`.

**Done when:** you can explain why no refund was requested for O07, and you have written the rule that would fix it: what `cancel_order` must do when a charge was started and its result is unknown.

### 3. Mark first, then send

Set `relay_order` to `mark-then-send`. The relay dies at the same moment as before.

**Done when:** you have found the count in `out/messages.csv` that shows what was lost (26 deliveries for 27 messages), and can name one kind of message for which you would accept that.

### 4. Kill the database too

In `steps.txt`, add the lines `kill postgres` and `up postgres` after the line for `worker-2`. This stops Postgres with SIGKILL and starts it again on the same data.

**Done when:** all eight checks still pass, and you can say which Postgres mechanism makes a checkpoint survive the crash.

## Failure modes

```sh
sh low-code/lab.sh break week-10 no-idempotency-key
sh low-code/lab.sh break week-10 no-fencing-token
sh low-code/lab.sh break week-10 receiver-forgets
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-idempotency-key` | The second request for O03 creates a second charge | One charge per order |
| `no-fencing-token` | A worker that froze saves a step for an order it no longer holds | The list of refused saves is empty |
| `receiver-forgets` | The message that was sent twice takes effect twice | Effects per message |

## Verify your work

- `sh low-code/lab.sh check week-10` ends with "all checks passed".
- For any line of `steps.txt` you can say which rows exist in Postgres right after it.
- You can name the check that would fail if the outbox row were written in a separate transaction, and design a kill that shows it.

## What is real and what is simulated

**Real:** the SIGKILLs, the lost answers, the Postgres transactions and row locks, the duplicate requests and the duplicate delivery.

**Simulated:** the card processor and the mailer are one small local program that keeps its memory for the whole run. Time is a number given to each worker, so nothing waits for a real lease. Workers run one after another here. In production they also run at the same moment, which the row lock in `save_step` is there for but this lab does not load-test. No money moves.

The database has no password. That is acceptable only because it holds made-up data on a network that nothing else can reach.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. The orders are made up.

```sh
sh low-code/lab.sh stop week-10
```

This removes the containers, the database and the scratch files. The downloaded images stay.

## References

- [PostgreSQL: explicit locking](https://www.postgresql.org/docs/17/explicit-locking.html)
- [Transactional outbox pattern](https://microservices.io/patterns/data/transactional-outbox.html)
- [Martin Kleppmann: how to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html), on why a lease needs a fencing token
- [Stripe: idempotent requests](https://stripe.com/docs/api/idempotent_requests), a real processor's version of the key used here
