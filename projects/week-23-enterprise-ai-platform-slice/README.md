# Week 23: Build one thin slice of an AI platform

**Level:** advanced · **Time:** 8 to 12 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A company has five AI prototypes. Each has its own model key, its own way of searching documents and its own idea of who may do what. When a customer got a refund nobody could explain, the logs said `support-bot` and nothing else.

The company wants a platform. The usual mistake is to build it layer by layer: six months of gateway, then six months of retrieval, with nothing usable until the end.

This project goes the other way. You get two complete workflows, kept as small as possible, that touch every layer: an answer with a verified source, and a refund that needs a second person. Your work is to understand the seams, break them on purpose and extend them.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Modular architecture | Keep modules apart with a rule a test enforces | `ports.py`, `release.py` |
| Versioned contracts | Tell a safe change from a breaking one | `contracts.py`, `compatibility.py` |
| Orchestration | Write workflows against ports, with every check in order | `runtime.py` |
| Approval | Bind an approval to one action, one other person and one use | `policy.py`, `runtime.py` |
| Audit | Record person, agent and tool with the effect itself | `store.py` |
| SDK design | Give callers types, retries and errors they can handle | `sdk.py` |

Start with `contracts.py`, `ports.py` and `runtime.py`. Those three explain the system. The rest are details behind a port.

## Architecture

```mermaid
flowchart TB
  cli[Command line] --> sdk[sdk.py]
  other[Other teams' programs] --> sdk
  sdk -->|HTTP, version 1| api[api.py<br>identity, validation, status codes]
  api --> runtime[runtime.py<br>two workflows]
  runtime --> ports{{ports.py}}
  retrieval[retrieval.py] -.implements.-> ports
  gateway[gateway.py<br>budget, fallback, model] -.implements.-> ports
  policy[policy.py] -.implements.-> ports
  store[store.py<br>runs, refunds, audit] -.implements.-> ports
  release[release.py<br>release check] --> sdk
```

It's a modular monolith: one process, strict borders inside. `runtime.py` can't import `store.py`. It only knows the `Store` protocol. `compose.py` is the one place that picks concrete parts.

The demo runs the real FastAPI app through its real HTTP interface, in memory. The model is a set of rules that copies the best-matching sentence. It isn't a language model, and it makes mistakes on purpose.

## Design decisions and trade-offs

**One process, not six services.** Splitting early gives you network failures between parts you still want to reshape. Borders inside one process cost almost nothing. Split a module out when it needs its own scaling, its own release rhythm or its own team.

**Borders are tested.** `release.py` reads every module's imports and compares them with an allow list. Without that, the first deadline would connect the runtime straight to the database.

**The model proposes and never decides.** For an action, the model only turns a sentence into a `Refund`. Policy reads the real order. An approval covers the hash of the exact proposal, so an altered one is refused.

**Money and its audit event share a transaction.** If the audit write fails, the refund is undone. That's possible because both live in one SQLite file. With an external payment provider you'd need an outbox and an idempotent receiver, as in week 10.

**The server is strict and the SDK is tolerant.** The server rejects unknown fields, so typing mistakes surface. The SDK ignores unknown reply fields, so the server can grow. If the SDK were strict too, even a safe addition would break every client.

**Citations are checked by code.** An answer passes only if the quoted sentence is really in a document retrieved for this tenant. That stops invented sources. It doesn't prove the sentence answers the question, and the release check shows one that doesn't.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-23-enterprise-ai-platform-slice
```

## Run it

```bash
uv run python -m w23_platform_slice demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The last part answers the question the company couldn't:

```text
  6 action.propose  waiting_for_approval  user:ana > agent:support-agent
  7 action.decide   approve               user:bo
  8 action.execute  completed             user:ana > agent:support-agent > tool:refunds.create
```

Ana asked, the agent proposed, Bo approved and the refund tool acted for Ana. Now run the release check, then raise the bar:

```bash
uv run python -m w23_platform_slice release
uv run python -m w23_platform_slice release --min-quality 0.95
uv run python -m w23_platform_slice contract
uv run python -m w23_platform_slice ask "Can I send a chair back?"
uv run python -m w23_platform_slice openapi
```

Quality is 14 of 15, which passes at 80% and fails at 95%. The miss is the `ask` example: the scripted model counts shared words, so "can I" pulls in a sentence about invoices. The answer is quoted correctly, cited correctly and useless. Fifteen questions written by the project's author also prove very little about real users.

`contract` shows four changes. Adding an optional reply field is safe. Removing a field, requiring a new one or returning a new status breaks somebody.

To use the API from another program, start a real server and open `http://localhost:8000/docs`:

```bash
uv run uvicorn --factory w23_platform_slice.compose:server --port 8000
```

The tokens in `fixtures/world.json`, such as `demo-ana`, stand in for a login system. Never use fixed tokens in a real one.

## Your tasks

### 1. Break the border, then add a module

Import `SqliteStore` inside a function in `runtime.py` and run `release`. Undo it. Then add a `feedback.py` module that stores a thumbs up or down for a run, with its own port and its own line in `ALLOWED`.

**Done when:** you've seen the border check fail, feedback works through the SDK, and `runtime.py` still imports only `contracts` and `ports`.

### 2. Make a change that clients survive

Add a `confidence` field to `Answer`. First predict what `release` will say if it's required in the reply, and what an older SDK would do. Then change it, run the snapshot test and update `fixtures/openapi.json` with the `openapi` command.

**Done when:** the compatibility check passes against the old snapshot, the new snapshot is committed, and you can explain why the same field in `AnswerRequest` would need a different approach.

### 3. Stop the second refund

Policy compares each refund with the original payment, but it doesn't add up earlier ones. Ask for 45.00 on order 1001 twice with different keys and watch both succeed. Fix it.

**Done when:** a test shows the second refund denied, the check and the payment sit in one transaction, and two requests sent together still pay once.

### 4. Audit what was refused

Failed approvals leave no trace today. Somebody trying hashes until one works would be invisible. Record refused decisions, including the reason.

**Done when:** the three failed attempts in the demo appear in the trail, and nothing secret or personal is stored in them.

### 5. Improve the wrong answer and measure it

Change how `ScriptedModel` picks a sentence so that `send-back` succeeds. Before you do, add ten questions of your own in the words a customer would use.

**Done when:** you've recorded the score on the old and new questions before and after, and named any question that got worse.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The model answers from memory | "How long is the warranty?" in the demo | The runtime refuses a draft with no verified source |
| A cited answer misses the point | `ask "Can I send a chair back?"` | Only evaluation. The citation check can't see it |
| The requester approves their own action | Ana's attempt in the demo | Policy compares approver and requester |
| A client retries a request | Same key in the demo | One run per key. A different body gives a 409 |
| The audit write fails halfway | The disk-full test | The refund is rolled back with it |
| Somebody edits an old audit event | The tamper test | Hashes chain the events. Cutting off the newest ones isn't detected |
| The main model is down | `assemble(main_model_up=False)` | Fallback, then a 503 that the SDK retries |

The audit chain shows tampering. It doesn't prevent it, because whoever controls the database can rebuild the whole chain. Copy the latest hash to a system with different administrators.

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-23` runs the tests, every documented command and the demo comparison.

The tests cover the public contract, the approval workflow, the audit trail and the architecture. Keep that split when you add your own. A contract test should fail when a client would break, and at no other time.

## Stretch challenges

- Generate a client in another language from `fixtures/openapi.json` and run one workflow with it.
- Replace `KeywordRetrieval` with your week 6 search behind the same port. No other module should change.
- Let approvals expire, with an injected clock.
- Move the store behind HTTP and list every new way the refund workflow can fail.

## Optional integrations

None are included. The natural place for one is the `Model` protocol in `gateway.py`, with two methods. A local model costs nothing and keeps text on your machine. A hosted model charges per token and receives the question and the retrieved passages. Keep the invented documents if you try it.

A production platform adds what this slice leaves out: real identity (OpenID Connect), a server database, traces, rate limits per user, streaming and more than one instance. The token budget here lives in memory and resets on restart.

## References

- [OpenAPI Specification](https://spec.openapis.org/oas/latest.html)
- [FastAPI: metadata and docs](https://fastapi.tiangolo.com/tutorial/metadata/) and [handling errors](https://fastapi.tiangolo.com/tutorial/handling-errors/)
- [Problem Details for HTTP APIs, RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html), a standard error shape worth adopting. This project uses a smaller one
- [HTTPX transports](https://www.python-httpx.org/advanced/transports/), used to call the app without a port
- AIMLJourney: [platform integration](https://aimljourney.com/read/w23-platform-integration) and [audit, actors and provenance](https://aimljourney.com/read/w23-audit-actor-provenance)
