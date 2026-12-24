# Week 10: Kill an agent mid-task and have it finish correctly

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A factory uses an agent overnight. When a pump fails, the agent asks a model which spare part to use, checks that it fits, orders it and tells the morning shift.

At 02:10 the server restarted. The agent began again from the top, paid for the same model calls, and ordered a second seal because the first order had gone through a moment before the restart. Another night it stopped halfway and nobody noticed until the shift started.

A good result is an agent you can kill at any moment. When a new process starts, it carries on from the last saved step, the supplier gets exactly one order, and the shift gets one message.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Checkpoints | Save progress after each step and resume from it | `store.py`, `commit` |
| State machines | Write an agent as named steps, including a loop | `flow.py` |
| Leases and fencing | Hand work to a new worker and refuse the old one | `store.py`, `claim` |
| Outbox and idempotency | Get one real effect from repeated attempts | `store.py`, `outside.py` |
| Retries and cancellation | Give up at the right time and undo what was sent | `store.py`, `worker.py` |
| Crash testing | Kill a process at an exact point and check the damage | `experiments.py` |

Read the files in this order: `flow.py`, `store.py`, `outside.py`, `worker.py`, `experiments.py`.

## Architecture

```mermaid
flowchart LR
  subgraph process[Worker process, can die at any time]
    loop[worker.py<br>claim, step, commit, deliver]
    flow[flow.py<br>look up, choose, check,<br>order, confirm, notify]
    loop --> flow
  end
  loop -->|one transaction:<br>checkpoint + outbox| db[(runtime.db<br>runs, checkpoints,<br>outbox, memory)]
  db -->|work left to do| loop
  loop -->|request + key| supplier[(outside.db<br>supplier, messages)]
  supplier -->|same key, same answer| loop
  flow -->|asks| model[Model stand-in]
```

Two database files matter here. A real supplier won't join your transaction, so there's always a moment when the supplier has acted and you haven't written it down. No design removes that moment. This one makes it harmless.

The model is a rule-based stand-in that likes cheap parts and ignores the size, so its first choice for the pump is wrong. A check written in code sends it back to choose again.

## Design decisions and trade-offs

**Steps describe effects, they don't perform them.** A step returns its new state plus "please place this order". Both are saved in one transaction, and a separate loop does the sending. This is the transactional outbox. If a step called the supplier itself, a crash before the save would lose the only record that an order exists.

**The receiver finishes the job.** After a crash the worker can't know whether its last request arrived, so it sends it again with the same key. The supplier must recognise the key and return its first answer. "Exactly once" is really "at least once" on one side and "ignore repeats" on the other. If your supplier has no such feature, look for a way to ask "do you already have order X?" before retrying.

**Fence every write.** A lease is a time-limited claim. A worker can pause for longer than its lease and wake up believing it still owns the run. So each claim gets a higher number, the fencing token, and a write with an old number is refused.

**Checkpoint after every step.** You lose at most one step, and pay for one write per step. Checkpointing only before expensive steps writes less and repeats more.

**Use SQLite.** Real transactions without a server make the ideas easy to see. SQLite allows one writer at a time, and the file lives on one machine. For several servers you'd move the same tables to PostgreSQL, or use a system such as Temporal.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-10-durable-agent-runtime
```

## Run it

```bash
uv run python -m w10_durable_runtime demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Part 2 starts a real Python process, ends it with `os._exit` at a chosen point, starts another and counts what the outside world saw:

```text
  killed at               ends as  orders  messages  model calls
  step_ran:2            succeeded       1         1            3
  effect_sent:1         succeeded       1         1            2
  Same crash, but the supplier ignores idempotency keys:
  effect_sent:1         succeeded       2         1            2  DUPLICATE
```

`step_ran:2` means the second time a step finished but wasn't yet saved. The answer from the model was lost, so the new worker asked and paid again. That's safe, and it isn't free. `effect_sent:1` is the dangerous one, right after the supplier accepted the order.

Now kill a worker at each of the 32 places one run passes through, then repeat it with a supplier that ignores keys:

```bash
uv run python -m w10_durable_runtime sweep
uv run python -m w10_durable_runtime sweep --receiver naive
uv run python -m w10_durable_runtime crash step_ran:4
```

The first sweep ends with 0 wrong outcomes. The second has 2, and exits with an error on purpose.

Time inside the runtime is simulated: when nothing is due, the clock jumps to the next due moment instead of sleeping. The processes, crashes and transactions are real. One command measures real time on your machine:

```bash
uv run python -m w10_durable_runtime overhead --steps 200
```

### Checkpoint or memory?

Part 6 runs the agent twice for the same pump. Checkpoints belong to one run. They record how far it got, and you can delete them when it's done. Memory belongs to the pump. "SEAL-B fits" stays after the first run's history is gone, and saves the second run both model calls. Mixing them up causes trouble in both directions: temporary guesses become lasting facts, or useful facts vanish when a run is cleaned up. The remembered part still goes through the check, because memory can be old.

## Your tasks

### 1. Predict the bill

Before running `crash`, write down the number of model calls you expect for `step_ran:1` to `step_ran:5`. Then run them.

**Done when:** all five predictions are explained, and you can say how a cache of model answers, keyed by run and step, would change each one. What could go wrong with that cache?

### 2. Remove one safety at a time

Make three broken versions, one after another. First, commit the checkpoint before inserting the outbox rows, in two transactions. Next, mark an effect as delivered before sending it. Last, use a random key for each send.

**Done when:** you have a table of which `sweep` lines fail for each version, whether the failure is a lost or a repeated effect, and all changes are undone.

### 3. Add a human approval step

Orders above $20 need a yes from a person. Add an `approve` step between `check` and `order` that waits the way `confirm` does, plus a command that records the decision.

**Done when:** a run for an expensive part survives a killed worker while it waits, continues after approval, ends without an order after a refusal, and your new step appears in `sweep`.

### 4. Tune the lease

Give one step a simulated length of 45 seconds, longer than the 30-second lease, and let a second worker look for work at the same time. Try leases of 10, 30, 60 and 300 seconds.

**Done when:** you have a table of wasted step runs and recovery time after a crash for each lease, and a rule for choosing one. Then add renewal during long steps and measure again.

### 5. Measure the price of safety

Run `overhead` with 200 and 2,000 steps. Predict how the three `synchronous` settings compare.

**Done when:** you can say what share of a two-second model call a checkpoint costs, and which failure each weaker setting stops protecting you from. The SQLite page in the references has the details.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The process dies after the supplier acted | `crash effect_sent:1` | The same key is sent again and the receiver ignores it |
| The process dies while saving | `test_nothing_is_saved_when_killed_inside_the_transaction` | One transaction for the checkpoint and the outbox |
| A slow worker wakes up and saves old work | Demo part 3 | The fencing token. Without it, a finished run goes back to `running` |
| A run is cancelled while an order is on its way | Demo part 4 | The order completes, then a `cancel_order` request follows |
| A worker waits by asking again and again | `test_waiting_worker_does_not_spin` | The answer wakes the run. An early version of this code spun for ever |
| Replaying an old run orders again | `test_fork_replays_from_a_checkpoint_and_really_orders_again` | Nothing. A fork is a new run with new keys, so its effects are real |
| The code changes while a run is waiting | Rename a step and resume an old run | Nothing here. Keep old step names until their runs finish |

`os._exit` imitates a crash of the program. It doesn't imitate a power cut, where the disk itself can lose recent writes. The sweep also kills one worker once per run, while a property-based test covers series of up to six crashes using exceptions in place of real process deaths.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-10` runs the tests, every command above and the comparison with the saved output. One test starts two worker processes on the same six runs and checks for exactly six orders.

## Stretch challenges

- Move the stores to PostgreSQL and claim work with `SELECT ... FOR UPDATE SKIP LOCKED`.
- Send effects from a separate process, so that a slow supplier can't hold up the steps.
- Write a `history` command that prints a run as a timeline, including who held each lease.
- Add a version number to saved state and a function that upgrades old checkpoints.

## Optional integrations

**LangGraph** offers the checkpoint part of this project ready-made. The ideas line up like this:

| Here | LangGraph |
| --- | --- |
| Run id | `thread_id` |
| `checkpoints` table | A checkpointer, such as `SqliteSaver` or `PostgresSaver` |
| `memory` table | A store, which is shared across threads |
| `fork` | Resuming from an earlier checkpoint with changed state |
| `confirm` waiting for an answer | `interrupt`, then resuming with a value |
| Outbox, keys, leases, fencing | Mostly your job. A checkpointer doesn't make a tool call safe to repeat |

When a LangGraph node is interrupted or fails, the node starts again from its beginning. Anything it did before that point happens twice unless you guard it, which is the same lesson as `effect_sent`. LangGraph runs locally for free. If you turn on hosted tracing, prompts and state leave your machine. It isn't installed or tested here.

## References

- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [SQLite: atomic commit](https://www.sqlite.org/atomiccommit.html) and [the `synchronous` setting](https://www.sqlite.org/pragma.html#pragma_synchronous)
- [Stripe API: idempotent requests](https://docs.stripe.com/api/idempotent_requests), a real receiver that works this way
- [How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html), which explains fencing tokens
- [Temporal documentation](https://docs.temporal.io/) for durable execution at larger scale
- AIMLJourney: [durable execution](https://aimljourney.com/read/w10-durable-execution) and [checkpoint versus memory](https://aimljourney.com/read/w10-checkpoint-vs-memory)
