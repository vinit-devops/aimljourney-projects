# Week 31: Process orders once when messages arrive twice, late or never

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented marketplace runs the checkout for many small shops. An order passes through three services: orders, inventory and payments. They used to call each other directly, so one slow service stopped all of them. Now they send events through a broker, a program that stores messages until the receivers have read them.

The outages stopped and stranger things began. A customer paid twice after a deploy. A cancellation arrived before the order it cancelled and vanished. One malformed event blocked a queue for a whole night. When a shop imported its back catalogue, everybody else's labels printed an hour late.

None of these were broker bugs. The broker delivered every message at least once, exactly as it promised. You'll build the parts that turn that promise into correct orders.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Partitions and offsets | Say what a broker does and doesn't promise | `broker.py` |
| Inbox, outbox, sequence | Make repeats and disorder harmless | `service.py` |
| Dead letters | Set aside a bad message without losing its successors | `service.py` |
| Sagas | Undo finished work when a later step fails | `services.py` |
| Eventual consistency | Measure how far a copy is behind and tell the reader | `services.py` |
| Auditing | Check the rules that must hold at the end | `system.py` |
| Fair scheduling | Share workers between large and small customers | `scheduler.py` |

Read them in that order. `service.py` is the heart of the project.

## Architecture

```mermaid
flowchart LR
  shop[Storefront events] --> broker[(Broker<br>topics, partitions, offsets)]
  broker <--> orders[Orders<br>saga state]
  broker <--> inventory[Inventory<br>stock and holds]
  broker <--> payments[Payments]
  payments -->|idempotency key| provider[Outside provider]
  broker --> page[Order page<br>read copy]
  broker --> dead[dead-letter topic]
  dead -->|repair and redrive| broker
```

Every service has its own database and handles each event in one local transaction: check the inbox, check the sequence number, change the business data, write the outgoing messages to the outbox. The offset is committed to the broker afterwards. A crash between the two repeats the event, and the inbox recognises it.

## Design decisions and trade-offs

**At least once, plus memory.** The inbox is a table of event ids already handled. Together they give the effect of "exactly once" inside one database. It grows with every event, so a real one needs an age limit longer than the longest possible replay.

**A sequence number per topic and key.** Partitions keep the order of what was written. They can't fix a producer that retried or a dead letter sent again days later. An event that is early gets parked until the gap closes. This costs a table and a rule about gaps that never close. If your events carry the full state, "newest version wins" is simpler.

**An outbox instead of publishing directly.** Saving to a database and then calling a broker leaves a moment where only one has happened. Here the message is a row in the same transaction. The price is a relay process, and duplicates when the relay crashes.

**One service steers the saga.** Orders decides every next step, so there is one place to look when an order is stuck. If each service reacted to the others' events, there would be less coupling and no such place.

**Undo in reverse, money first.** A refund is a new transaction, not a deletion. The provider's record shows both.

**The outside provider needs a key.** Our transaction can't cover somebody else's system. We send the event id as an idempotency key, so asking again returns the same payment. Without such a promise, you would have to ask "did this happen?" before retrying.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-31-event-driven-order-processor
```

## Run it

```bash
uv run python -m w31_event_processor demo
```

The databases, transactions and killed processes are real. The orders, the payment provider and the scheduling times are invented. The full output is in [expected/demo.txt](expected/demo.txt). The parts to compare are 3 and 6:

```text
3. The whole history arrives again, shuffled
  207 old events published again, 207 recognised as duplicates
  business effects changed: False

6. The same replay without inbox, sequence or idempotency keys
  207 events again: 0 problems before, 58 after, 18 customers charged more than once
```

Notice "0 problems before". The unprotected version is fine until the first replay, which is why it passes its tests and reaches production.

Part 5 starts a worker process and kills it with `os._exit`:

```text
  payments:after_effect   exit 9, 5 payment calls before, 1 repeated after, audit problems: 0
```

The provider had taken the money and our database didn't know yet. After the restart we asked a second time with the same key, and it recorded one payment.

Then try your own mixture:

```bash
uv run python -m w31_event_processor replay --copies 2 --seed 5
uv run python -m w31_event_processor replay --unsafe --copies 1
uv run python -m w31_event_processor crash --at payments:after_effect
uv run python -m w31_event_processor schedule --big 1000 --small 45 --workers 8
```

`replay` also sends the first round of orders twice and shuffled. Its `parked` count shows how many events had to wait for an earlier one.

In the scheduling part, the small shops' median wait falls from 57.5 to 0.3 seconds with the same four workers. The large shop's last job finishes later: it starts after 112 seconds instead of 74. Fairness moves the waiting, it doesn't remove it. The simulated jobs all take one second, which is kinder than real life.

## Your tasks

### 1. Find the protection that matters

Protections come in layers here. Remove one at a time: the inbox check, the parking branch, and the provider's idempotency key. Before each run, predict which tests fail.

**Done when:** you have a table of protection, predicted failures and actual failures, and can explain any protection whose removal broke less than you expected.

### 2. Alert on a gap that never closes

An event can stay parked forever if its predecessor was lost. Record when each event was parked, using an injected clock, and list those older than a limit.

**Done when:** a test shows that a waiting cancellation is reported after the limit, and is no longer reported once the missing order arrives.

### 3. Add shipping to the saga

After payment, a shipping service must accept the order. It refuses addresses it can't reach. A refusal must refund the money and release the stock.

**Done when:** the audit covers shipments, the property test passes with some refused addresses, and no refused order keeps its money or its stock.

### 4. Measure how long a copy is behind

Let the order page process only every tenth round of `System.run`. Record its lag after each round, first with 24 orders and then with 240.

**Done when:** you have both series, know whether the lag returns to zero, and have written the sentence a customer should see while it hasn't.

### 5. Give a shop more weight

Let `FairByShop` accept weights, so a shop with weight 2 gets twice the worker time under load. Predict the median waits first.

**Done when:** a test shows roughly a 2 to 1 share while both shops have work waiting, and an unweighted shop still finishes.

### 6. Change the number of partitions

Run the same orders with 1, 4 and 16 partitions. Then think about changing 4 to 8 while events are still unread.

**Done when:** you can say why the results are the same here, and describe how one order's events could overtake each other during the change.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Crash after the work, before the offset | `crash --at payments:before_ack` | The inbox |
| Crash after an outside call, before our commit | `crash --at payments:after_effect` | The provider's idempotency key |
| Crash after publishing, before noting it | `crash --at orders:after_publish` | Same event id, so the receiver skips it |
| A poisoned message blocks a lane | Part 4 of the demo | Three tries, then the dead-letter topic |
| A timeout is mistaken for poison | `test_transient_failure_is_retried_and_never_dead_lettered` | A separate error type that never counts as a try |
| A customer sees an older state than before | `read` without `at_least` | The version the reader saw last |
| Provider forgets its keys after a day | Kill a worker at `payments:after_effect`, empty the `moves` table, then recover | Nothing here. Check how long yours remembers them |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-31` also runs every command above and compares the demo with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Run each service as its own process and kill them at random for a minute. The audit must stay empty.
- Compact a topic: keep the newest record per key. Work out which topics here would survive that.
- Add a version to the event format and let old and new consumers read the same topic.
- Add a nightly job that compares our orders with the provider's list and reports differences.

## Optional integrations

**Apache Kafka** uses the same words: topics, partitions, offsets and consumer groups. This broker leaves out replication, rebalancing between consumers in a group, retention and everything about networks. It also has one consumer per group. Kafka's transactions cover reading from and writing to Kafka. They don't cover your database or a payment provider, so the inbox and the keys stay necessary. Kafka is free to run locally. A managed cluster costs money even when idle and holds your events.

**Temporal** and similar workflow engines store saga state and retries for you. You still write the compensations, and calls to the outside still need to be safe to repeat.

## References

- [Apache Kafka documentation](https://kafka.apache.org/documentation/) on delivery semantics and consumers
- [Transactional outbox](https://microservices.io/patterns/data/transactional-outbox.html) and [saga](https://microservices.io/patterns/data/saga.html) patterns
- [SQLite transactions](https://www.sqlite.org/lang_transaction.html)
- AIMLJourney: [event ordering](https://aimljourney.com/read/w31-event-ordering) and [the saga pattern](https://aimljourney.com/read/w31-saga-pattern)
