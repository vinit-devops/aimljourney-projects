# Week 21: Build an AI gateway that keeps budgets and promises

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Five product teams call language models directly. Each has its own provider key, its own retry loop and no spending limit. Last month a batch job ran overnight and used the budget of the whole department. When the provider had an outage, one team's fallback sent patient questions to a service that was never approved for them.

An **AI gateway** is one front door for all these calls. Teams ask for a service by name, and the gateway decides who may call, what it may cost, where it goes and what happens when something breaks.

That puts a lot of responsibility in one place. You'll build the difficult parts yourself: the ones that go wrong under load, in the middle of an answer, or when the client walks away.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Fallback | Decide when a second path may answer | `gateway.py` |
| Circuit breakers | Skip a failing path, then test it carefully | `breaker.py` |
| Budgets | Reserve before a call and settle after it | `ledger.py` |
| Rate limits and idempotency | Handle bursts and repeated requests | `ledger.py` |
| Tenant-scoped caching | Reuse answers without leaking them | `ledger.py`, `gateway.py` |
| Contracts and catalog | Publish a stable v1 API that hides providers | `contracts.py`, `app.py` |

A **tenant** is a team or customer with its own key, limits and data. An **idempotency key** is a label the client puts on a request, so that sending it twice has the same effect as sending it once.

Read the files in this order: `contracts.py`, `ledger.py`, `breaker.py`, `providers.py`, `gateway.py`, `app.py`. `lab.py` assembles everything for the demo and the tests.

## Architecture

```mermaid
flowchart LR
  client[Product team] -->|v1 contract| app[app.py<br>key, status codes, stream]
  app --> gateway[gateway.py<br>order of checks]
  gateway <--> ledger[(ledger.py<br>SQLite: bucket, budget,<br>replays, cache)]
  gateway --> breakers[breaker.py<br>one per path]
  breakers --> managed[managed path<br>scripted fake]
  breakers --> own[self-hosted path<br>scripted fake]
```

A request passes these checks in order: key, rate limit, service and data rules, cache, then idempotency key and budget together. Money is reserved last, because every earlier check is cheaper. After the call, the reservation is replaced by the real cost.

## Design decisions and trade-offs

**Reserve the worst case, then settle.** The gateway doesn't know how long an answer will be. It holds the price of the longest allowed one and gives back the rest afterwards. The budget holds under any number of parallel requests. In return, some requests are refused although their real cost would have fitted.

**No fallback after visible output.** Once a client has read three words, a second model would continue with a different sentence. The gateway sends an `error` event and lets the client decide. If the client asked for the complete answer, nothing has been shown yet, so a restart is fine. Both attempts are paid for.

**Not every failure deserves a second try.** A 503 or a silent connection says something about the provider. A rejected request says something about the request. Sending refused content to the next provider until one accepts it would turn the fallback into a way around safety rules.

**Data rules beat availability.** The clinic's data must stay in the account. When the self-hosted path is down, the clinic gets a 503, even though the managed path works.

**SQLite for shared state.** One `BEGIN IMMEDIATE` transaction reads the total and writes the reservation, so two gateway processes on one machine can't both take the last cent. Several machines need a shared database such as PostgreSQL, or Redis with a script that runs atomically. The breakers live in memory, so each process learns about an outage by itself.

**Exact cache only.** The key is a hash of the whole request, together with the tenant. A semantic cache, which reuses answers to similar questions, would hit more often and would sometimes be wrong.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-21-ai-gateway
```

## Run it

```bash
uv run python -m w21_ai_gateway demo
```

The models are fakes that return a fixed sentence and fail on command. The HTTP layer, the breaker, the streaming and the SQLite ledger are real code. The complete output is in [expected/demo.txt](expected/demo.txt). Compare these two cases:

```text
4. connection lost after three words, client is streaming
    200 stream: 3 pieces, then error
    calls: managed 1, own 0
5. the same loss, client waits for the full answer
    200 from model (own model), $0.000021
    calls: managed 1, own 1
```

The provider failed in the same way both times. What changed is how much the client had already seen. Case 5 costs $0.000021 instead of the usual $0.000014 for the own model, because three words from the managed path are on the bill as well.

Then look at the budget race:

```text
  only check     30 accepted,  0 refused, spent $0.000636 of $0.000200: OVER BUDGET
  reserve first   5 accepted, 25 refused, spent $0.000106 of $0.000200: within budget
```

Checking the total before each call accepts all thirty, since none has cost anything yet. Reserving stops the overspend. It also refuses four requests that would have fitted, as nine at the real price stay within the budget. The gap between the maximum and the typical answer length causes that, and you can change it:

```bash
uv run python -m w21_ai_gateway burst --requests 30 --budget 200000 --max-tokens 100
uv run python -m w21_ai_gateway failures
uv run python -m w21_ai_gateway catalog --tenant clinic
```

## Your tasks

### 1. Find the price of caution

The answer has 12 words. Predict how many of 30 requests are accepted with `--max-tokens` set to 12, 20, 50 and 100, then run `burst` for each.

**Done when:** you have a table of accepted requests and money spent, and one sentence of advice for teams that always send the highest limit.

### 2. Charge for silence

A provider that accepts a call and then says nothing may still bill the input. The gateway currently records zero for a timeout. Decide on a rule and implement it in `events`, marked as an estimate.

**Done when:** a new test shows that a `hang` fault followed by a successful fallback costs more than the answer alone, and that a 503 still costs nothing.

### 3. Warn before the wall

Add a `warning` field to `/v1/usage` that appears when 80% of the budget is settled or held. Think about whether a reservation that will mostly be returned should trigger it.

**Done when:** tests cover a value below, at and above the threshold, and existing clients of the endpoint would keep working.

### 4. Tune the breaker

Write a small experiment with `ManualClock` and a provider that fails 30% of the time at random, from a fixed seed. Compare thresholds of 2, 3, 5 and 10 over 1,000 requests. Predict which wastes the most calls and which avoids a mostly healthy path for too long.

**Done when:** you can show failed calls and skipped calls per threshold for at least three seeds, and explain why counting consecutive failures is a weak signal for a path that is only partly broken.

### 5. Break the tenant boundary on purpose

Remove `tenant` from the cache lookup in `ledger.py` and run the tests. Then restore it and do the same for the idempotency lookup.

**Done when:** you've seen a test fail for each change, and can describe what a customer would have received in both cases.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Parallel requests overspend | `burst`, first line | A reservation in the same transaction as the check |
| A crash leaves money reserved | `test_reservation_of_a_killed_process_is_kept_as_unclear` | Reservations expire, and are kept as `unclear` for comparison with the invoice |
| Two answers are glued together | Case 4 | No fallback after output on a live stream |
| A client leaves and nobody pays | Case 9 | Closing the stream settles an estimate |
| Everybody tests a recovering provider at once | `test_half_open_breaker_lets_only_one_request_through` | One probe at a time |
| A retry is answered and billed twice | Send the same `Idempotency-Key` twice | The stored answer is replayed at no cost |
| The provider bills more than was reserved | Not shown here | Only a margin of 50% on counted input. Watch the difference |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-21-ai` also runs every command above and compares the demo with the saved output.

Know what this proves and what it doesn't. The budget tests use real threads and a real killed process. Tokens are counted as words, though, so amounts won't match any provider. The demo keys sit in a fixture file; a real gateway stores only hashes and connects to the company's sign-in system. Cached answers and replays are stored as plain text, and real ones need encryption and a deletion rule.

## Stretch challenges

- Put the breaker state into the ledger so that several processes share it. Measure how many extra failed calls you avoid.
- Add a monthly budget period with a reset, and decide which month pays for a request that crosses midnight.
- Hold back the last ten words of a live stream and check them for a forbidden phrase before sending them on.
- Add weights, so that 5% of the traffic goes to a new path, always for the same tenants.

## Optional integrations

**A model behind an OpenAI-compatible endpoint.** Write a class with the same `stream` method as `ScriptedProvider`. Yield the text pieces, then one `Tokens` value from the reported usage. Turn connection errors and 5xx responses into `ProviderDown`, and content errors into `ProviderRejected`. This project includes no such adapter. A local model is free and keeps the text on your machine. A hosted one charges per token and receives every message.

**LiteLLM.** Its proxy offers aliases, routing, fallbacks, budgets per key and caching without writing them yourself. After this project you'll know which questions to ask it: what happens in the middle of a stream, and how strict the budget is under parallel load.

## References

- [LiteLLM: routing and load balancing](https://docs.litellm.ai/docs/routing) and [budgets and rate limits](https://docs.litellm.ai/docs/proxy/users)
- [SQLite: transactions](https://www.sqlite.org/lang_transaction.html) on `BEGIN IMMEDIATE`
- [Circuit breaker pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker) in the Azure Architecture Center
- [FastAPI: custom responses and streaming](https://fastapi.tiangolo.com/advanced/custom-response/)
- AIMLJourney: [The AI gateway](https://aimljourney.com/read/w21-ai-gateway) and [Quotas and budgets per tenant](https://aimljourney.com/read/w21-quotas-and-budgets)
