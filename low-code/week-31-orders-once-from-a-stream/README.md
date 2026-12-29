# Handle every order once from a stream that repeats itself

**Week 31: Messaging and workflow correctness**

## The problem

A shop sends every order event through Kafka: placed, paid, shipped. A worker reads them and keeps the order book in Postgres. Last month the worker crashed right after saving. It started again, read the same messages again, and two customers were charged twice. The quick fix was to save the reading position first. The next crash then lost ten messages.

A good result is an order book that matches the till after crashes, repeats and broken messages, and that can be rebuilt from the stream.

## What you will learn

- Read partitions, offsets, consumer groups and lag from Kafka's own output.
- Explain why a crash gives you either repeats or gaps, and choose repeats.
- Make an event take effect once, using a key in the database.
- Choose a message key that keeps the right things in order.
- Set broken messages aside without stopping the rest, then replay a topic.

## Architecture

```mermaid
flowchart LR
  P[Order events<br/>key = order] --> T[(Kafka topic orders<br/>3 partitions)]
  T -- group shop --> W[One batch,<br/>one transaction] --> I[(Inbox:<br/>event id is unique)] --> O[(Orders and<br/>payments)]
  W -- can't be used --> D[(Topic orders-dead<br/>with the reason)]
  T -- group auditor --> L[Lag for each partition]
  T -- group replay --> R[(Empty tables)]
  R -. must be equal .- O
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Save the work, then the position | Save the position first | Losing a message is fine, as with a live temperature. |
| Event id as identity | Partition and offset as identity | The sender can never send twice. |
| Order number as key | No key | Events don't depend on each other. Load then spreads more evenly. |
| Put broken messages aside | Stop at the first one | Every message depends on the one before. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Apache Kafka](https://kafka.apache.org/documentation/) | 4.3.1 | Apache-2.0 | Topics, groups and offsets, with its own command-line tools |
| [PostgreSQL](https://www.postgresql.org/docs/17/app-psql.html) | 17 | PostgreSQL License | Inbox, order book and checks |

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-31             # shows what would be downloaded
sh low-code/lab.sh setup week-31 --download  # downloads it, at most 360 MB
```

## Run it

```sh
sh low-code/lab.sh check week-31
```

`steps.txt` is the whole story in Kafka commands, so read it first. Results are in `low-code/.lab/week-31-orders-once-from-a-stream/out/`.

1. Open `read-1.txt`. Each line shows the partition, the offset, the key and the message. All events of one order sit in one partition, in the order they were sent.
2. Open `read-2.txt`. The worker crashed before Kafka noted its position, so the ten morning messages come again, with the same offsets.
3. Find event E14. It is in the topic twice, at two different offsets, because the sender didn't get an answer and tried again.
4. Compare `orders.csv` with `fixtures/till.csv`.

| Read | Delivered | Delivered before |
| --- | --- | --- |
| Morning | 10 | 0 |
| Noon, after the crash | 21 | 10 |
| Evening | 4 | 0 |

In the evening the shop is four messages behind, and all four wait in partition 1. The other two partitions are up to date. A second worker in the group wouldn't help here, because Kafka gives a partition to only one worker of a group.

| File | What it is |
| --- | --- |
| `steps.txt` | Topics, sends, reads and crashes |
| `fixtures/morning.txt`, `noon.txt`, `evening.txt` | Messages as `key\|message` |
| `db/tables.sql` | The inbox, and the table of allowed state changes |
| `db/work.sql` | What the worker does with a batch |
| `db/checks.sql` | The checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-31`. `git checkout low-code/week-31-orders-once-from-a-stream` puts the originals back.

### 1. Repair a broken message

Event E17 says "fifty" where it should say 50. Write the corrected line to `fixtures/repaired.txt`. After the evening work in `steps.txt`, send it to `orders`, read one message as `shop` into `read-4.txt`, and handle it with a copy of `db/work-3.sql`. The replay must now read 26 messages. Add `O7,50` to the till.

**Done when:** order O7 is paid and all checks pass. Then look at the broken event E13 and say why sending a repaired copy of it could charge a customer twice.

### 2. Try to remove the lag with more partitions

Predict what happens to the evening lag if `orders` has six partitions. Then change the number in `steps.txt`.

**Done when:** you have seen that all four messages still wait in one partition, and that three partitions stay empty. Say what would spread the load, and what you would give up for it.

### 3. Crash again in the evening

Let the evening read also forget its position. Then read four messages again into `read-4.txt` and handle them.

**Done when:** `deliveries.csv` shows a fourth read in which all four messages were delivered before, and every check still passes.

### 4. Accept a payment without an order

Event E21 pays for order O9, which nobody placed. Add a line to the `allowed` table in `db/tables.sql` that lets `paid` follow `none`.

**Done when:** O9 appears with a payment of 10, and you can explain the three checks that fail. Decide whether the shop should keep that money, wait for the missing event or set it aside, and who makes that decision.

## Failure modes

```sh
sh low-code/lab.sh break week-31 offset-is-the-id
sh low-code/lab.sh break week-31 key-by-event
sh low-code/lab.sh break week-31 position-saved-first
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `offset-is-the-id` | The inbox recognises a place in the topic, not an event. The sender's repeat has a new place, so O5 pays 160 instead of 80. | The till |
| `key-by-event` | Events of one order land in different partitions. "Paid" is handled before "placed". The crash hides the damage, because the second delivery repairs the orders. | The partition check, the dead letters and the replay |
| `position-saved-first` | Kafka notes the position, then the worker dies. Ten messages are never handled. | The till, and later events that suddenly have no order |

## Verify your work

- `sh low-code/lab.sh check week-31` ends with "all checks passed".
- You can point to a repeat caused by Kafka and one caused by the sender, and say how their offsets differ.
- You can explain lag for one partition from two numbers.
- You can say why a replay is only safe because of the inbox.

## What is real and what is simulated

**Real:** the Kafka broker, its partitions, groups and positions, and the repeats after a crash. The reads are done with Kafka's own console tools. The transactions, keys and checks run in Postgres.

**Simulated:** the shop, its orders and the till. The "crash" is a reader that ends without saving its position. Nothing is killed. The worker is a sequence of commands, so there is always only one, and two workers sharing a group are explained but not shown. The sender's repeat is written in the file.

One broker has no copies of the data. A real cluster needs several, and settings that decide how many must confirm a message.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All orders are made up. The broker has no password, because nothing outside the lab can reach it.

```sh
sh low-code/lab.sh stop week-31
```

## References

- [Apache Kafka: design, including delivery guarantees](https://kafka.apache.org/43/design/design/)
- [Apache Kafka: basic operations](https://kafka.apache.org/43/operations/basic-kafka-operations/)
- [PostgreSQL: INSERT and ON CONFLICT](https://www.postgresql.org/docs/17/sql-insert.html)
- [PostgreSQL: JSON functions](https://www.postgresql.org/docs/17/functions-json.html)
- [PostgreSQL: testing whether text is valid input](https://www.postgresql.org/docs/17/functions-info.html)
