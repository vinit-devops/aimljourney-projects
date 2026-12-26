# Test a gateway that has to keep its budget

**Week 21: AI gateway and enterprise platform design**

## The problem

Four teams share one model account. Last month one team's loop used the whole budget. When the provider had an outage, every application retried at once. And after a server crash, nobody could say whether the last requests had been paid for.

A good result is one door in front of the models that keeps each team inside its limits, hides an outage, and can account for every charge, including the ones it is unsure about.

## What you will learn

- Reserve the highest possible cost before a call, and settle the real cost after it.
- Limit speed and money separately, for each tenant.
- Open a circuit breaker, and find out safely when the provider is back.
- Make retries safe with an idempotency key.
- Decide what to do about a request whose result was lost.

## Architecture

```mermaid
flowchart TD
  C[Request] --> K{Known key?}
  K --> I{Seen before?} -- yes --> RP[Same answer, no charge]
  I --> H{In this tenant's<br/>cache?} -- yes --> CA[Cached answer]
  H --> B{Bucket has<br/>a token?} -- no --> E1[429]
  B --> R{Highest cost fits<br/>the budget?} -- no --> E2[402]
  R -- reserve --> P[Primary, unless<br/>its breaker is open]
  P -- fails --> F[Fallback]
  P & F --> S[Settle the real cost]
  R & S -.-> L[(Ledger on disk)]
```

The gateway is a supplied program with seven numbered steps, so you can read each rule in one place. Mockoon plays the two providers.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Reserve first, settle later | Add up costs after each call | A soft budget, where going over is acceptable. |
| Keep the full charge for a lost request | Refund it | The provider can tell you what happened to that request. Then ask it, and correct the ledger. |
| Cache for one tenant | Share cached answers | Public content that is the same for everyone. |
| Breaker counts failures in a row | Breaker uses an error rate | High traffic, where a few failures in a row are normal. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | The two model providers |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied gateway and client |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Checks the client log against the ledger |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-21-bud             # shows what would be downloaded
sh low-code/lab.sh setup week-21-bud --download  # downloads it, at most 220 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-21-bud
```

The client sends 33 requests. The last one makes the gateway exit after the provider answered and before the ledger was updated. The lab starts the gateway again on the same ledger and sends three more. `expected/tenants.csv` shows the money, in millionths of a dollar:

| tenant | budget | total | paid requests | lost | given back |
| --- | --- | --- | --- | --- | --- |
| acme | 100000 | 8317 | 7 | 1 | 8759 |
| globex | 100000 | 7864 | 10 | 0 | 16475 |
| initech | 100000 | 5580 | 5 | 0 | 6525 |
| tiny | 5000 | 3348 | 3 | 0 | 3906 |

In `expected/requests.csv`, look for:

- **R17 to R19.** The burst runs out of tokens. R20, from another tenant at the same moment, is fine.
- **R21 to R26.** Three failures, then two requests that skip the primary, then one trial that finds it working.
- **R31 and R32.** Refused, although the tenant still has money left. The highest possible cost would not fit.
- **R33 to R35.** The crash, a retry that is a new paid attempt, and a second retry that is free.

| File | What it is |
| --- | --- |
| `gateway.json` | Tenants, limits, prices, breaker and cache settings. The keys are made up |
| `fixtures/` | The requests before and after the crash |
| `mock/mock.json` | The two providers, opens in the Mockoon desktop app |
| `stub/server.mjs` | Supplied gateway |
| `client.mjs` | Supplied client |
| `sql/report.sql` | Report and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-21-budget-keeping-gateway/`, then use `sh low-code/lab.sh run week-21-bud` to see the new results. `git checkout low-code/week-21-budget-keeping-gateway` puts the originals back.

### 1. Give the small tenant one more request

The tenant `tiny` has a budget of 5,000 and spent 3,348. A fourth request is refused. Without changing the budget, find the field in `fixtures/before-crash.csv` that lets it through.

**Done when:** R31 succeeds because its `max_tokens` is lower, and you can explain to a developer why a generous limit on answer length blocks their own requests.

### 2. Tune the breaker

Set `failures` to 1 in `gateway.json` and run the lab. Then try 5.

**Done when:** you can say which requests call a dead provider in each case, and why a different check fails each time. Name one risk of a breaker that opens after a single failure.

### 3. Shorten the memory

Set `open_ms` to 2000. The provider is healthy again by the time the trial request arrives, but what would happen if it were still down?

**Done when:** you can point to the request that made the trial call this time (R25), and describe the cost of trying too often during a long outage.

### 4. Settle the lost request

The ledger keeps R33 at its full reservation of 2,445, although the retry R34 was charged 1,116. Write the steps a person or a job should follow to correct it, using a usage report from the provider.

**Done when:** your steps say what to match on, what to do if the provider has no record, and why the gateway must not guess.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-21-bud charge-without-reserving
sh low-code/lab.sh break week-21-bud one-cache-for-everyone
sh low-code/lab.sh break week-21-bud crash-forgets-the-reservation
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `charge-without-reserving` | The gateway only checks what was already spent. | The tenant that ends above its budget. |
| `one-cache-for-everyone` | All tenants share one cache. | A tenant that gets an answer made for another one. |
| `crash-forgets-the-reservation` | After a crash, open reservations are refunded. | The missing charge for the lost request. The budget looks healthier than it is. |

## Verify your work

- `sh low-code/lab.sh check week-21-bud` ends with "all checks passed".
- You can trace one request through all seven steps using `gateway.json` and `requests.csv`.
- You can say why the retry after the crash was charged again, and what would avoid that.
- For each tenant, the client log and the ledger tell the same story.

## What is real and what is simulated

**Real:** the gateway logic, the ledger on disk, the provider timeout, the 503 responses, the process exit and the restart.

**Simulated:** the providers, their answers, prices and token counts. Request times are virtual, so the bucket and the breaker follow the `time_ms` column instead of a clock.

The limits live in the memory of one gateway, so a restart refills the buckets. Several gateways would need shared limits and a shared ledger. The keys are plain text for the demo.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-21-bud
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: compare with a real gateway

This route was not run when the project was tested. [LiteLLM](https://docs.litellm.ai/docs/) is an open-source gateway. Its documentation describes [keys](https://docs.litellm.ai/docs/proxy/virtual_keys), [budgets](https://docs.litellm.ai/docs/proxy/users) and [routing with fallbacks](https://docs.litellm.ai/docs/routing). Use the requests in this lab as an acceptance test. Check what it does with a repeated request and with a crash before you rely on it, because this lab makes no claim about either.

## References

- [LiteLLM: routing and fallbacks](https://docs.litellm.ai/docs/routing)
- [LiteLLM: budgets and rate limits](https://docs.litellm.ai/docs/proxy/users)
- [Mockoon: response rules](https://mockoon.com/docs/latest/route-responses/dynamic-rules/)
- [Node.js: SQLite](https://nodejs.org/docs/latest-v22.x/api/sqlite.html)
