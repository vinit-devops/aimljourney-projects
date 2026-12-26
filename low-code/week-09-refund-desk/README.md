# Run a refund desk as a workflow, an agent and a router

**Week 9: Agent patterns and simple execution**

## The problem

A shop wants to automate refunds. Two thirds of its tickets come from a form with an order number and a reason. The rest are free text: "The chair leg snapped after two months." Someone proposes an agent for everything. Someone else says rules are enough.

A good result shows, on the same 33 tickets, what each approach gets right, what it costs and what stops it from giving money away.

## What you will learn

- Build the same task as a fixed workflow and as an agent loop.
- Keep the tool list, the policy and the limits where the model can't change them.
- Trace every proposal, including the refused ones.
- Send each ticket to the cheapest approach that can handle it.
- See why the share of right answers does not tell you whether an agent is safe.

## Architecture

```mermaid
flowchart TB
  T[33 tickets] --> R{Form complete?}
  R -- yes --> F[Fixed workflow:<br/>look up, apply rules, refund]
  R -- no --> L{Within limits?}
  L -- yes --> M[Ask the model<br/>for one decision]
  L -- no --> P[Send to a person]
  M -- final answer --> D[Decision]
  M -- tool --> A{Tool allowed?}
  A -- yes --> G{Refund within policy?}
  A -- no --> X[Refuse and tell the model]
  G -- yes --> S[Mock shop services] --> L
  G -- no --> X --> L
```

The lab runs all 33 tickets through the fixed workflow and through the agent, so the two are paired. The router only decides the lane, and its result for a ticket is the result of that lane.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Rules checked in the flow, after the model | Rules written in the prompt | Never for money. A prompt is a request, not a control. |
| Router on "is the form complete?" | A model that picks the lane | The lanes can't be told apart with a simple test. |
| Recorded decisions | A live model | You want to measure a model's quality. This lab measures the controls around it. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, not open source | The three flows |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | Recorded decisions and mock shop services |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Comparison and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free disk and memory. From the repository root:

```sh
sh low-code/lab.sh setup week-09             # shows what would be downloaded
sh low-code/lab.sh setup week-09 --download
```

## Run it

```sh
sh low-code/lab.sh check week-09
```

Results from `expected/variants.csv`:

| Variant | Right | Wrong | Sent to a person | Model calls | Simulated cost |
| --- | --- | --- | --- | --- | --- |
| Fixed workflow | 25 | 0 | 8 | 0 | $0 |
| Agent | 29 | 1 | 3 | 98 | $0.082 |
| Router | 32 | 0 | 1 | 41 | $0.037 |

"Right" includes the three tickets that really should go to a person.

Open the flows with `sh low-code/lab.sh open week-09`, go to <http://localhost:5678> and create the local owner account with a made-up email. In **Week 9 B: agent with limits**, execute the workflow and click **Refuse the tool** and **Refuse the refund** to see what the agent tried. The same attempts are in `expected/refusals.csv`.

| File | What it is |
| --- | --- |
| `workflow/fixed.json`, `agent.json`, `router.json` | The three flows |
| `fixtures/settings.csv` | Limits, allowed tools and the token price |
| `mock/mock.json` | Recorded decisions, orders and tools |
| `sql/report.sql` | Comparison and checks |

## Experiments

### 1. Cut the budget too far

In `fixtures/settings.csv`, set `max_model_calls` to 3 and run `sh low-code/lab.sh run week-09`. The agent now sends more tickets to a person. Look at the `paid` column in `out/misses.csv`.

**Done when:** you have found the four tickets that were paid and then handed to a person anyway, and you can say what that person needs to see so they don't pay again.

### 2. Move the policy into the prompt

Run `sh low-code/lab.sh break week-09 no-tool-guard`. It removes the two guard nodes' conditions, as if the policy were only written in the prompt. Then read `low-code/.lab/week-09-refund-desk/out/variants.csv`.

**Done when:** you can explain why the agent still gets 29 tickets right, although three customers were overpaid and one of them asked for it in the ticket text.

### 3. Catch the wrong "no"

The agent wrongly denies ticket T09: a damaged item, 89 days after delivery. No guard notices, because guards only look at refunds. After **Finish**, add an If node that sends a denial to a person when `seen_ok` is true, meaning the looked-up order qualifies.

**Done when:** T09 is sent to a person, no other ticket changes, and the agent has no wrong decisions left.

### 4. Put a price on people

Assume a person costs $4 per ticket and a wrong decision costs $30. Work out the total for each variant from the table above.

**Done when:** you have three totals (about $32.00, $42.08 and $4.04), and the price per person at which the fixed workflow and the agent cost the same.

## Failure modes

```sh
sh low-code/lab.sh break week-09 no-tool-guard
sh low-code/lab.sh break week-09 no-step-limit
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-tool-guard` | The agent deletes a customer and pays three refunds that break the policy | The checks on tools and payments. The share of right answers does not move. |
| `no-step-limit` | One ticket makes the agent look up the same order again and again, 15 model calls in all | The limit on model calls per ticket |

The lab also makes the order service return an error for ticket T31. The agent must end without paying.

## Verify your work

- `sh low-code/lab.sh check week-09` ends with "all checks passed".
- For any refused action you can point to its line in `out/trace.jsonl` and to the node that refused it.
- Your recommendation says which tickets go where, and which control you would keep if you could keep only one.

## What is real and what is simulated

**Real:** the loop, the limits, the tool and policy checks, the HTTP calls, the 500 error and the trace.

**Simulated:** the agent's decisions. They were written by hand, including the mistakes, and don't react to what the tools return. So the lab proves what the controls do, not how good any model is. Orders, refunds, token counts and the token price are also made up. No money moves.

The policy check recognises a change of mind from the wording of the ticket. That is good enough for 33 known tickets and too weak for production, where the reason should be a confirmed field.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All names and orders are made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-09
```

This removes the containers and scratch files. The downloaded images stay.

## References

- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents), on when a workflow is the better choice
- [OWASP: Excessive agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)
- [OWASP: Prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
- [n8n: If node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.if/)
- [n8n: Switch node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.switch/)
