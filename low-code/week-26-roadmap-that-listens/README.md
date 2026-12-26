# Run a roadmap that listens to evidence

**Week 26: Leadership, portfolio and roadmap defence**

## The problem

Seven AI projects started with confident plans. Six weeks later some are used and some are not, but all of them still have a green status. One has cost $180,000, and nobody wants to be the person who stops it.

A good result is a review that takes ten minutes: each project gets one decision, the reason is written down, and the decision follows from what people did rather than from what the plan promised.

## What you will learn

- Describe a project as a range of futures instead of one number.
- Update that range with real use.
- Put gates for ownership and risk before any calculation of value.
- Ignore money that is already spent.
- Fit the remaining work into the team you have.

## Architecture

```mermaid
flowchart LR
  P[Plan: ranges] --> F[2,000 futures<br/>for each project]
  U[Six weeks of use] --> F
  F --> O{Owner and<br/>runbook?}
  O -- no --> H1[Hold]
  O -- yes --> R{Risk under<br/>control?}
  R -- no --> H2[Hold]
  R -- yes --> V{Can it still<br/>pay back?}
  V -- no --> S[Stop]
  V -- yes --> L{Likely<br/>enough?}
  L -- no --> M[Shrink]
  L -- yes --> C[Continue]
```

DuckDB makes the forecast. The rules of the board are IF nodes in n8n, where everyone can see and argue about them.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Weigh futures by how well they match real use | Ask the team for a new estimate | There is no real use yet. |
| Fixed gates before the forecast | One score for everything | Never for ownership and risk. A good forecast would buy its way past them. |
| Rules in a visual flow | A meeting without rules | You have three projects and one owner for all of them. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The review board |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Forecast, schedule and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-26             # shows what would be downloaded
sh low-code/lab.sh setup week-26 --download  # downloads it, at most 430 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-26
```

The run takes under a minute. From `expected/minutes.csv`:

| Project | Decision | Chance to earn what is still to be spent |
| --- | --- | --- |
| R1 Support reply drafts | continue | above 99% |
| R2 Contract clause finder | shrink | 62% |
| R3 Automatic refunds | hold | above 99%, but its control is missing |
| R4 Meeting summaries | stop | 32% |
| R5 Sales email writer | hold | above 99%, but nobody owns it |
| R6 Search over manuals | continue | above 99% |
| R7 Forecast helper | continue | 99% |

`expected/what_we_learned.csv` shows the change of mind. From the plan alone, R4 had a 66% chance and R2 only 24%. Six weeks of use turned both around. `expected/schedule.csv` fits the continued work into 45 people-weeks: R6 and R1 start now, and R7 waits.

Then open the flow and follow the data through it:

```sh
sh low-code/lab.sh open week-26
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, and open **Week 26: the review board**. Choose **Execute workflow** and follow R4 and R5 through the gates.

To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`. Then run `sh low-code/lab.sh run week-26`.

| File | What it is |
| --- | --- |
| `workflow/review-board.json` | The rules, ready to import |
| `fixtures/initiatives.csv` | Seven projects with owners, risks, costs and ranges |
| `fixtures/outcomes.csv` | Active users in the first six weeks |
| `sql/forecast.sql` | Futures before and after the evidence |
| `sql/report.sql` | Minutes, schedule and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-26-roadmap-that-listens/`, then use `sh low-code/lab.sh run week-26` to see the new results. `git checkout low-code/week-26-roadmap-that-listens` puts the originals back.

### 1. Argue about one number

In the node **Is that likely enough?**, change 0.8 to 0.6. Save the workflow and run the lab.

**Done when:** you can name the project that now continues (R2), say why it still doesn't start this quarter, and write one sentence that defends 0.8 or 0.6 for your own company.

### 2. Find the price that saves R4

R4 stops because $90,000 is still to be spent. In `fixtures/initiatives.csv`, lower that number until the decision changes. Leave the $180,000 already spent alone.

**Done when:** you know that R4 becomes "shrink" somewhere near $70,000, and you can explain why changing the money already spent would make no difference.

### 3. Decide too early

Hold the review after three weeks. In `sql/forecast.sql`, change `read_csv('fixtures/outcomes.csv')` to `read_csv('fixtures/outcomes.csv') WHERE week <= 3`.

**Done when:** you can show that the board now stops R2 and keeps R4, the opposite of the decision after six weeks. The check "six weeks of use narrowed every forecast" fails too: find the project whose range grew, and say what a board should do when that happens.

### 4. Put the missing control in place

Set the control of R3 to `in place` in `fixtures/initiatives.csv` and run the lab.

**Done when:** you can say which project loses its place this quarter because of R3 (R1), and who you would have to tell.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-26 too-much-spent-to-stop
sh low-code/lab.sh break week-26 owner-gate-skipped
sh low-code/lab.sh break week-26 evidence-ignored
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `too-much-spent-to-stop` | Two rules let a project continue when more than $100,000 was already spent. | The check that compares every "continue" with its chance to pay back. |
| `owner-gate-skipped` | The first gate always says yes, so a project without an owner continues. | The check on owners, which reads the board and not the flow. |
| `evidence-ignored` | Every future counts the same, whatever happened in the first six weeks. | The comparison of the forecast before and after the evidence. |

## Verify your work

- `sh low-code/lab.sh check week-26` ends with "all checks passed".
- You can explain the decision on R4 to the person who runs it, without mentioning the money already spent.
- You can say which projects would get a different decision if the limits were 0.4 or 0.6.
- Every hold names what must happen before the next review.

## What is real and what is simulated

**Real:** the forecast arithmetic, the update with observed use, the n8n flow and the schedule.

**Simulated:** the projects, their costs, the number of users and the value of a user.

Six weeks are little evidence, and the S-curve is an assumption: a project that grows in another way will be judged wrongly. The value of one user for one week is the weakest number on the board, so measure it before you stop real work.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-26
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [n8n: IF node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.if/)
- [NIST AI Risk Management Framework](https://www.nist.gov/itl/ai-risk-management-framework)
- [Google SRE book: launch coordination](https://sre.google/sre-book/reliable-product-launches/)
- [DuckDB: window functions](https://duckdb.org/docs/stable/sql/functions/window_functions)
