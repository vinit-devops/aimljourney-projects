# Put three model providers behind one contract

**Week 3: Model APIs, structured outputs and model evaluation**

## The problem

A support team wants a model to sort tickets into billing, access, bug and how-to questions. Three providers are on the table. Each one returns a different JSON shape, and each fails in its own way: one refuses, one wraps its JSON in chat, one invents a category. The team has been comparing them by trying a few tickets in three browser tabs.

A good result is one flow that treats all three the same, one row for every ticket and provider, and a routing rule backed by numbers.

## What you will learn

- Turn different wire formats into one shape, in one place.
- Tell valid JSON apart from an answer that meets the contract.
- Repair a broken answer once, and know which failures a repair can't fix.
- Compare providers on the same tickets instead of comparing averages.
- Route each kind of ticket to the cheapest provider that is good enough.

## Architecture

```mermaid
flowchart LR
  T[36 tickets] --> R[One request<br/>per provider]
  R --> P1[alpha] & P2[beta] & P3[gamma]
  P1 & P2 & P3 --> A[Adapter:<br/>one shape]
  A --> S{Meets the<br/>schema?}
  S -- yes --> K[One row per<br/>ticket and provider]
  S -- broken JSON or<br/>wrong category --> F[Ask once more] --> A2[Adapter and<br/>schema check] --> K
  S -- refusal, 429,<br/>timeout --> K
  K --> Q[SQL report:<br/>errors, pairs, routing]
```

n8n runs the flow, Mockoon plays the three providers and DuckDB grades the result.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Adapter nodes inside the flow | A gateway such as LiteLLM | Several applications share the same providers. Week 21 covers gateways. |
| One repair attempt | Repair until valid | Never without a limit. Each attempt costs a full request. |
| Grading in SQL, outside the flow | Grading in the flow | A few cases that nobody needs to compare later. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The visual flow |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | The three mock providers |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The report |

## Set up

You need Docker with Compose v2, about 2 GB of free disk and 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-03-compare-model-providers             # shows what would be downloaded
sh low-code/lab.sh setup week-03-compare-model-providers --download  # downloads it, about 530 MB
```

## Run it

```sh
sh low-code/lab.sh check week-03-compare-model-providers
```

This starts an empty n8n, imports the workflow, runs it and compares the results with `expected/`. It takes under a minute. Read `expected/providers.csv` first:

| Provider | Correct of 36 | Repairs tried / worked | Cost per 1,000 correct answers |
| --- | --- | --- | --- |
| alpha | 33 | 0 / 0 | $1.07 |
| beta | 30 | 5 / 4 | $0.32 |
| gamma | 23 | 3 / 2 | $0.05 |

Then open the flow and look at the data moving through it:

```sh
sh low-code/lab.sh open week-03-compare-model-providers
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, open **Week 3: three providers, one contract** and choose **Execute workflow**. Click the node **Parse reply** to see which answers were not JSON, then **Name the outcome: reply** to see how each was classified.

To keep an edited workflow, use **Download** in the n8n menu and save it over `workflow/compare-providers.json`. Then run `sh low-code/lab.sh run week-03-compare-model-providers` to see its results.

| File | What it is |
| --- | --- |
| `workflow/compare-providers.json` | The n8n workflow, ready to import |
| `mock/mock.json` | The three providers, opens in the Mockoon desktop app |
| `fixtures/` | Tickets, human labels and made-up prices |
| `sql/report.sql` | Grading, pairs, routing rule and checks |
| `expected/` | The results you should get |

## Experiments

### 1. Price the last few correct answers

In `sql/report.sql`, raise the routing threshold from 0.80 to 0.90 and run the lab. Work out what the change costs per 1,000 tickets of each kind.

**Done when:** you can say which kind of ticket changed provider, how many more tickets are answered correctly and what each extra correct answer costs.

### 2. Give rate limits a second chance

A 429 is worth retrying after a wait, unlike a refusal. In n8n, open **Call the provider**, and in its settings turn on **Retry on fail**. Execute the workflow and look at the 429 rows. They are unchanged, because the node is set to never treat a status code as an error. Add a branch after **Name the outcome: reply** that waits one second and asks again when the outcome is `rate_limit`.

**Done when:** the three rate-limited tickets show a second attempt, refusals still show one, and you can explain why check 3 now fails and how you would rewrite it.

### 3. Add a fourth provider

In Mockoon, duplicate the `gamma` route as `delta` and change the field names in its replies. In n8n, add `delta` to **Ask all three** and teach the two **Adapter** nodes its format. Add a price for it.

**Done when:** `out/providers.csv` has a `delta` row with 36 tickets and you changed nothing after the adapter nodes. The checks that count 108 rows will fail; say what they should count instead.

### 4. Ask whether 36 tickets are enough

Read `expected/paired.csv`. alpha and beta disagree on nine tickets: alpha alone is right on six and beta alone on three. If they were equally good, each disagreement would be a coin toss. Work out how often nine tosses land at least as unevenly as 6 to 3, in either direction.

**Done when:** you have the probability (about 0.51), and one sentence telling the team whether this data proves that alpha is better than beta.

## Failure modes

Each fault replaces one file. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-03-compare-model-providers repair-never-works
sh low-code/lab.sh break week-03-compare-model-providers schema-check-too-loose
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `repair-never-works` | Every repair returns the same broken answer | The share of repairs that worked. Without that number you would keep paying for useless second requests. |
| `schema-check-too-loose` | The check accepts any category, so `login` gets through | The SQL report checks the categories again, outside the flow that made the mistake. |

## Verify your work

- `sh low-code/lab.sh check week-03-compare-model-providers` ends with "all checks passed".
- Your routing decision names the threshold, the evidence for each kind of ticket and what would change your mind.
- You can point to one ticket for each error type: timeout, rate limit, refusal, broken schema and wrong meaning.

## What is real and what is simulated

**Real:** the n8n run, the HTTP calls, the timeout, the 429s, the schema check, the repair and every count in the report.

**Simulated:** the providers. Their replies, prices, token counts and latencies are fixtures, so this lab says nothing about any real model. The labels were written by one person. A real comparison needs your own tickets, at least two people labelling a sample and several runs, because model output varies.

A timed-out request is counted here as free. A real provider may still charge for it.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All tickets are made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-03-compare-model-providers
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: a real local model

This route was not run when the project was tested. With [Ollama](https://docs.ollama.com/api/introduction) installed, import the workflow into your own n8n, point one provider at Ollama's chat endpoint with `"stream": false`, and add an adapter for its reply. Use the made-up tickets, not real ones, and expect different numbers on every run.

## References

- [n8n: HTTP Request node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.httprequest/)
- [n8n: import and run workflows from the command line](https://docs.n8n.io/deploy/host-n8n/configure-n8n/use-the-command-line)
- [Mockoon: templating and data buckets](https://mockoon.com/docs/latest/data-buckets/overview/)
- [JSON Schema: getting started](https://json-schema.org/learn/getting-started-step-by-step)
- [NIST/SEMATECH e-Handbook of Statistical Methods](https://www.itl.nist.gov/div898/handbook/)
