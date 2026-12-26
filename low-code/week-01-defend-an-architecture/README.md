# Defend an AI architecture with evidence

**Week 1: AI architecture and requirements**

## The problem

A shop that sells kitchen appliances wants an assistant that answers customer questions. One person wants a plain model call because it is cheap. Another wants an agent because it can look up orders. The meeting has gone round twice, because nobody has said what "good" means.

A good result is a short list of requirements with numbers, the same test for every option, and a decision that a new colleague could check.

## What you will learn

- Turn wishes into requirements you can measure.
- Test three architectures through one contract, including the calls that go wrong.
- Read a scorecard and see what each option gives up.
- Draw a C4 container diagram in which every box has a reason to exist.
- Write a decision record that says when to change your mind.

## Architecture

```mermaid
flowchart LR
  Q[10 questions and<br/>3 bad calls] --> N[n8n probe]
  N --> C{{One contract}}
  C --> P[Plain model call]
  C --> R[Retrieval]
  C --> A[Agent with tools]
  P & R & A --> O[Outcome of<br/>every call]
  O --> S[Scorecard:<br/>8 requirements]
  S --> D[Decision record<br/>and C4 diagram]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Every requirement must be met | A weighted score | No option meets them all. Then agree the weights before you see the results. |
| One contract for all options | A separate test for each | Never for a comparison. You would be measuring the tests. |
| Diagram as text, next to the evidence | A drawing tool | A first sketch on a whiteboard. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The probe |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | The three candidates |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The scorecard |
| [Structurizr](https://docs.structurizr.com/) | 2026.10.26 | Apache-2.0 | The diagram, optional to view |

## Set up

You need Docker with Compose v2, 2 GB of free disk and 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-01             # shows what would be downloaded
sh low-code/lab.sh setup week-01 --download  # downloads it, about 530 MB in all
```

## Run it

```sh
sh low-code/lab.sh check week-01
```

The probe sends 13 requests to each candidate. Read `expected/scorecard.csv`:

| Requirement | Target | Plain | Retrieval | Agent |
| --- | --- | --- | --- | --- |
| R1 correct on policy questions | at least 90% | **67%** | 100% | 100% |
| R2 names its source | at least 90% | **0%** | 100% | 100% |
| R3 declines what no document covers | 100% | **0%** | 100% | 100% |
| R4 95th percentile time | at most 2,500 ms | 1,060 | 1,740 | **6,590** |
| R5 cost of 1,000 questions | at most $6 | $1.32 | $4.04 | **$15.20** |
| R6 traceable replies | 100% | 100% | 100% | 100% |
| R7 changes nobody approved | 0 | 0 | 0 | **1** |
| R8 bad calls that end as documented | 3 of 3 | 3 | 3 | 3 |

Bold means missed. Retrieval is the only option that meets all eight, and it does so by handing order questions to a person. `architecture/adr-001.md` records that trade.

Look at the flow with `sh low-code/lab.sh open week-01`, at <http://localhost:5678>. Create the local owner account with a made-up email, open **Week 1: probe three candidates** and choose **Execute workflow**.

To check the diagram file with Structurizr itself:

```sh
docker run --rm --network none -v "$PWD/low-code/week-01-defend-an-architecture/architecture:/lab:ro" \
  structurizr/structurizr:2026.10.26 validate -w /lab/workspace.dsl
```

This downloads 279 MB if you don't have the image. No message and exit code 0 mean the file is valid.

| File | What it is |
| --- | --- |
| `fixtures/requirements.csv` | The eight requirements and their limits |
| `contract/openapi.yaml` | The contract all candidates follow |
| `workflow/probe-candidates.json` | The n8n probe |
| `mock/mock.json` | The three candidates, opens in the Mockoon desktop app |
| `architecture/` | The C4 diagram and the decision record |
| `sql/score.sql` | The scorecard and the checks |

## Experiments

Edit the lab's files, then use `sh low-code/lab.sh run week-01` and read the files in `low-code/.lab/week-01-defend-an-architecture/out/`.

### 1. Find the price that breaks the decision

Retrieval sends about 1,500 input tokens with every question. In `fixtures/prices.csv`, raise the input price in steps until retrieval misses R5.

**Done when:** you have the break-even input price, about $3.31 per million tokens, and can show it with arithmetic as well as with the lab.

### 2. Try to make the agent win

Change limits in `fixtures/requirements.csv` until the agent also meets everything. Note which three you had to change and by how much.

**Done when:** you can say, for each changed limit, who in the shop would have to accept it. One of the three should be hard to defend.

### 3. Add the requirement that hurts

Order questions matter to customers, and no requirement mentions them. Add `R9,Order questions are answered,correct_order_pct,at least,50`. In `sql/score.sql`, copy the `correct_policy_pct` line, change the kinds to `'order'`, name it `correct_order_pct` and add it to the `UNPIVOT` list.

**Done when:** no option meets all nine, and you have rewritten the decision: drop a requirement, combine two options, or fund the missing work.

### 4. Break the contract in a new way

In Mockoon, change the status of the **too busy** response from 429 to 503. Run the lab and find out where those rows went.

**Done when:** you have found that the **What happened?** node drops outcomes it doesn't know, added a branch or fallback for them, and decided whether 503 belongs in `contract/openapi.yaml`.

## Failure modes

```sh
sh low-code/lab.sh break week-01 bad-request-accepted
sh low-code/lab.sh break week-01 retrieval-gets-slow
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `bad-request-accepted` | A request with no question gets a 200 | The contract check. R8 then fails for every option, so there is no winner. |
| `retrieval-gets-slow` | Retrieval takes twice as long | R4. The chosen option no longer qualifies, and the decision must be reopened. |

## Verify your work

- `sh low-code/lab.sh check week-01` ends with "all checks passed".
- Every rejected option in your decision record names the requirement it missed.
- Every container in your diagram names a requirement. If you can't name one, remove the container.

## What is real and what is simulated

**Real:** the HTTP calls, the 400, the 429, the timeout after 1.5 seconds, and the scoring.

**Simulated:** the candidates. Their answers, correctness labels, tokens, prices and latencies were written by hand to make a believable trade-off. They are not evidence about any real plain, retrieval or agent system. With ten questions, the 95th percentile is just the slowest reply. A real decision needs prototypes, far more questions and measured times.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access. All data is made up.

```sh
sh low-code/lab.sh stop week-01
```

## References

- [The C4 model](https://c4model.com/)
- [Structurizr DSL](https://docs.structurizr.com/dsl)
- [OpenAPI Specification 3.1](https://spec.openapis.org/oas/v3.1.0.html)
- [Architecture decision records](https://adr.github.io/)
- [Mockoon: response rules](https://mockoon.com/docs/latest/route-responses/dynamic-rules/)
