# Week 34: Stream agent events that survive a lost connection

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12, uv and a browser for one optional step

## The problem

Northwind Returns, an invented company, has an agent that checks refund requests. A run takes a minute or two, so the support team watches its progress in a browser. Then somebody walks into a lift. The connection drops, the page reconnects, and two steps are missing. On another day a step shows up twice, and a colleague asks whether the refund was made twice as well.

There are quieter problems too. A laptop that went to sleep makes the server hold on to thousands of unsent events. The page shows internal tool names that only auditors should see. And a new release renamed a field, which broke every page that was still open.

You'll work on a stream where a reader can vanish at any moment and still end up with each event exactly once.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Reconnect and replay | Join stored events to live ones with no gap and no duplicate | `stream.py` |
| Slow consumers | Put a limit on what one stalled reader can cost you | `stream.py`, `experiments.py` |
| Audit events | Keep a separate, append-only record for people who investigate | `store.py` |
| Event versions | Read old rows, serve old clients, spot breaking changes | `schema.py` |
| Authorization | Check access per run, and keep checking while a stream is open | `app.py`, `stream.py` |

Read `schema.py` and `store.py` first, then spend most of your time in `stream.py`. It is about 130 lines and every branch is there for a reason.

## Architecture

```mermaid
flowchart LR
  agent[agent.py<br>scripted agent] -->|1. commit| log[(SQLite<br>events)]
  agent -->|same transaction| audit[(SQLite<br>audit)]
  agent -->|2. publish| broker[Broker<br>bounded queue per reader]
  log -->|replay after Last-Event-ID| stream[stream.py]
  broker -->|live| stream
  stream -->|SSE| browser[Browser or client.py]
  browser -->|reconnect with last id| stream
  audit --> auditor[Auditor endpoint]
```

Server-sent events (SSE) are a plain HTTP response that doesn't end. Each event is a few lines of text, and one of them can be an `id`. When the connection breaks, a browser's `EventSource` reconnects on its own and sends the last id it saw in a `Last-Event-ID` header. The browser does that much for you. Filling the gap is the server's job.

## Design decisions and trade-offs

**Commit first, publish second.** The database is the truth and the in-memory queue is a shortcut. If the process dies between the two, the reader gets the event from the log after reconnecting. The other order could show an event that was never saved.

**Subscribe, then read the log, then skip what was already sent.** Something can arrive while you read old events. If you subscribe afterwards, you lose it. If you subscribe first and don't check numbers, you send it twice. The `seam` command measures all three versions. In this small server the SQLite read never gives way to other tasks, so the first mistake can hide. It appears as soon as you use an async database driver or a second thread, and task 5 lets you watch that happen.

**Cut a slow reader loose.** Each reader has a queue of fixed size. When it fills up, the server sends what is queued, says `stream.lagged` and closes. The reader comes back with its last id and catches up from the log.

**Reset honestly.** Logs get trimmed. If the missing events are gone, the server sends `stream.reset` with a snapshot and the event number that snapshot belongs to. Pretending the gap was filled would be worse than admitting it.

**Two records, one transaction.** Clients get a short summary. The audit table gets the tool, the order and who did what. They commit together, so neither can exist without the other. Database triggers refuse updates and deletes, which stops accidents. An administrator could remove the triggers, a problem that week 37 takes on.

**SSE or WebSocket?** Here data flows one way, so SSE fits: it is ordinary HTTP, and resuming is part of the browser API. Pick WebSocket when the client also talks often, as in voice or shared editing. You would then write the resume logic, heartbeats and message ids yourself. The log and the seam stay the same with either.

**When this design is wrong.** The broker lives in one process. With two server processes, a reader connected to one won't hear live events written by the other. Put Redis or PostgreSQL `LISTEN/NOTIFY` in its place and keep the log. For thousands of runs and many independent consumers, look at Redis Streams or Kafka, which offer replay by position as a built-in feature.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-34-replayable-agent-event-stream
```

## Run it

```bash
uv run python -m w34_event_stream demo
```

The agent is a fixed script and no model is called. The HTTP app, the SQLite log and the broken connections are real, except that requests reach the app inside one process instead of through a network socket. The full output is in [expected/demo.txt](expected/demo.txt). The part to study:

```text
  order of work            received  lost  repeated
  read, then subscribe           11     5         0
  subscribe, then read           21     0         5
  same, skip seen ids            16     0         0
```

The first row is the version most people write. It passes every test in which nothing happens during the join. Now push harder:

```bash
uv run python -m w34_event_stream seam --burst 20
uv run python -m w34_event_stream flaky --events 200 --drop-every 7
uv run python -m w34_event_stream slow --queue 8 --burst 40
uv run python -m w34_event_stream schema
```

To see it in a browser, start a local server and open `http://127.0.0.1:8034`. It keeps its database in `.runs/`, and stops with Ctrl+C:

```bash
uv run uvicorn w34_event_stream.app:local_app --factory --port 8034 --timeout-graceful-shutdown 1
```

Start a run, stop the server after two steps, then start it again. The page reconnects, picks up the missed event and learns that the run was interrupted. The notification button asks for permission only after you click it, and the page notifies you only when its tab is hidden. These are local notifications from an open page. Reaching someone whose tab is closed needs the Push API and a service worker.

## Your tasks

### 1. Predict the cost of a bad connection

Write down how many connections `flaky` needs for 200 events when the connection breaks after every 1, 7 and 50 events. Then run all three.

**Done when:** you have a formula that matches the `connections` line in all three runs, and gaps and duplicates are zero each time.

### 2. Size the queue

Keep `--burst 40` and try `--queue` at 1, 8, 41 and 42. The burst is followed by one closing event, so think about what counts. Predict each time whether the server tells the reader to reconnect.

**Done when:** you can name the smallest queue that avoids a reconnect, and you have written down a queue size for a service with 2,000 readers and events of 2 KB, with the memory it could use in the worst case.

### 3. Ship version 3 of an event

Add a `model` field to `step.finished` and rename `tokens` to `total_tokens`. Run `breaking_changes` on versions 2 and 3 first. Then write the upcaster and the downcaster.

**Done when:** a new test stores rows of versions 1, 2 and 3 in one run, and clients that ask for each version get valid payloads for all of them.

### 4. Limit connections per user

One user with 40 open tabs holds 40 queues. Refuse the sixth open stream for a user with status 429. Free the slot when a stream ends for any reason, including a reader who hangs up.

**Done when:** a test opens five streams with `AsgiStream`, sees the sixth refused, closes one and then connects successfully.

### 5. Break the seam yourself

In `stream.py`, remove the `event.seq > sent` check and run `uv run pytest -x tests`. Restore it. Next, move the `subscribe` line to just above `while True:` and run them again. They still pass, because nothing can run between the last read and the subscription. Now add `await asyncio.sleep(0)` right above the moved line. It stands in for an async database driver.

**Done when:** you can name a test that fails for the first change and one for the last, and explain why the middle one passed. Then put the file back.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Events vanish while a reader joins | `seam`, first row | Subscribing before the replay |
| A sleeping reader fills the server's memory | `slow --queue 8` | Bounded queue, then a reconnect from the log |
| A proxy closes a quiet connection | Set `heartbeat` very high behind a real proxy | A comment line every 15 seconds |
| The reader asks for events that were trimmed | Part 4 of the demo | `stream.reset` with a numbered snapshot |
| Someone keeps watching after losing access | `test_revoking_access_closes_an_open_stream` | Access is checked before each live event and each heartbeat |
| A crash leaves a run "running" for good | Stop uvicorn in the middle of a run | Startup marks unfinished runs as failed |
| You roll back after writing newer events | `upcast` raises for an unknown version | Nothing automatic. Release readers before writers |

Access is not checked again between events of one replay, because the whole replay belongs to a request that was just authorized.

## Verify your work

```bash
uv run pytest tests
```

The most important test lets Hypothesis pick the number of events, the breaking point and the queue size, and requires each event exactly once. From the repository root, `uv run python tools/validate.py week-34` runs the tests, the commands and the comparison with the saved output.

## Stretch challenges

- Add a WebSocket endpoint over the same log. Count the lines you needed for things that `EventSource` gave you for free.
- Stream model tokens as events. Compare one log row per token with one row per 20 tokens, both in rows and in what a reconnecting reader sees.
- Run two server processes on one database and make live events reach both.

## Optional integrations

None needed. If you export these events to an observability tool such as an OpenTelemetry backend, send ids, durations and counts by default. Goals and summaries can contain customer data, and a hosted backend charges for volume.

The sign-in is for your own machine only: fixed demo tokens, no expiry and no TLS. Use your identity provider before anybody else can reach the server.

## References

- [Server-sent events in the HTML standard](https://html.spec.whatwg.org/multipage/server-sent-events.html) for the format and the reconnect rules
- [MDN: using server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)
- [MDN: Notifications API](https://developer.mozilla.org/en-US/docs/Web/API/Notifications_API)
- [ASGI specification](https://asgi.readthedocs.io/en/latest/specs/www.html) for the messages `AsgiStream` sends
- [Redis Streams](https://redis.io/docs/latest/develop/data-types/streams/)
- AIMLJourney: [reconnect and replay](https://aimljourney.com/read/w34-reconnect-and-replay) and [backward-compatible events](https://aimljourney.com/read/w34-backward-compatible-events)
