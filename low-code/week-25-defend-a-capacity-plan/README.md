# Defend a capacity plan with numbers

**Week 25: Principal-level system design and interviews**

## The problem

You are in a design review with three proposals: a support chat, a contract search and a meeting summariser. Every proposal says "it scales" and "hosting it ourselves is cheaper". Nobody shows a number, and the migration plan is a list of names on a slide.

A good result is a sheet that anyone can check: how busy the busiest hour is, how many GPUs that needs, what both options cost, and which assumption would change your mind.

## What you will learn

- Go from daily users to requests per second, tokens, GPUs and money.
- Size for the busiest hour and check it hour by hour.
- Find the assumption that matters most, so you know what to measure first.
- Order a migration by dependencies.
- Review a design memo against its own evidence.

## Architecture

```mermaid
flowchart LR
  C[Cases] & A[Assumptions:<br/>low, base, high] & H[Traffic by hour] --> S[Sizing and cost]
  S --> F[What flips<br/>the answer?]
  S --> R[Replay 24 hours]
  M[Design memo] --> V{Matches<br/>the sheet?}
  S --> V
  D[Dependencies] & P[Migration plan] --> W{Anything moved<br/>too early?}
```

The CSV files are the part you own. You can open them in any spreadsheet program. DuckDB does the arithmetic the same way every time.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Low, base and high for each assumption | One best guess | The decision is cheap to reverse. |
| Change one assumption at a time | Change all of them at random | Assumptions move together, or you need a probability. Week 26 does that. |
| SQL over CSV files | A spreadsheet with formulas | One person uses it once. Formulas are hard to review and easy to break. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | All calculations and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-25             # shows what would be downloaded
sh low-code/lab.sh setup week-25 --download  # downloads it, at most 40 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-25
```

The run takes a few seconds. From `expected/sizing.csv`:

| case | busiest requests per second | gpus | API per month | self-hosted per month | cheaper |
| --- | --- | --- | --- | --- | --- |
| contract search | 0.73 | 2 | $2,736 | $20,840 | buy |
| meeting notes | 9.17 | 11 | $51,300 | $47,120 | build |
| support chat | 3.67 | 2 | $5,040 | $20,840 | buy |

Only the meeting notes favour hosting, and only just. `expected/what_flips_the_answer.csv` shows that every one of the eight assumptions can turn that answer around. For the other two cases, none can. `expected/hour_by_hour.csv` replays the day: meeting notes run at 66.7% in the busiest hour and 25.3% on average, so most of the hardware waits most of the time.

| File | What it is |
| --- | --- |
| `fixtures/cases.csv` | Three products and their traffic |
| `fixtures/assumptions.csv` | Eight assumptions, each with a low, base and high value |
| `fixtures/hours.csv` | Share of the daily traffic in each hour |
| `fixtures/services.csv` | What each service depends on |
| `fixtures/plan.csv` | Your migration waves |
| `fixtures/memo.csv` | The numbers claimed in the design memo |
| `sql/capacity.sql` | Sizing, sensitivity, reviews and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-25-defend-a-capacity-plan/`, then use `sh low-code/lab.sh run week-25` to see the new results. `git checkout low-code/week-25-defend-a-capacity-plan` puts the originals back.

### 1. Decide what to measure first

Suppose you spend a day on a load test and now know the output speed: 900 low, 1,000 base, 1,100 high. Put that in `fixtures/assumptions.csv` for `output_tokens_per_second_per_gpu` and run the lab.

**Done when:** you can show that the low value still flips the answer, but by $1,660 a month where it used to be about $33,800, and you can name the assumption you would measure next.

### 2. Grow until hosting wins

Support chat has 40,000 daily users and should buy. Write down your guess of how many users make hosting cheaper. Then change `daily_users` in `fixtures/cases.csv` until the answer changes. You will need more than one run.

**Done when:** you have a range of 100,000 users that contains the change (it lies between 600,000 and 700,000), and can explain why the hosting cost grows in steps.

### 3. Move two services at a time

Your team can move at most two services in one wave. Edit `fixtures/plan.csv` to respect that and every dependency.

**Done when:** the checks pass with five waves, and you can explain why eight services in four waves is impossible here even though four times two is eight.

### 4. Write the claim before the calculation

Add a case to `fixtures/cases.csv`: `code review,500,20,12000,1500,0,0`. Before you run the lab, estimate three of its numbers by hand and add them to `fixtures/memo.csv`.

**Done when:** the memo review marks each of your three claims, and you found the mistake behind every wrong one. The sheet says 2 GPUs and $2,700 a month for the API.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-25 sized-for-the-average-hour
sh low-code/lab.sh break week-25 search-moves-before-its-documents
sh low-code/lab.sh break week-25 memo-from-memory
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `sized-for-the-average-hour` | The sheet divides the daily traffic by 24 hours. Hosting then looks so cheap that no assumption seems to matter. | The replay of the day, which finds overloaded hours, the empty list of flips, and the memo, which no longer agrees. |
| `search-moves-before-its-documents` | The search index moves in wave 1, but the documents it reads move in wave 2. | The comparison of the plan with the dependency list. |
| `memo-from-memory` | Somebody typed an older cost into the memo. | The memo review, which shows both numbers side by side. |

## Verify your work

- `sh low-code/lab.sh check week-25` ends with "all checks passed".
- You can say for each case what you recommend and which measurement would change your mind.
- You can explain why the average load is low although the peak is nearly at the limit.
- Your migration plan has a reason for each wave.

## What is real and what is simulated

**Real:** the arithmetic, the replay of the day, the search for assumptions that flip the answer, the dependency check and the memo review.

**Simulated:** every input. Traffic, prices, GPU speeds and the cost of operations are invented. Do not reuse them.

The model is simple. It ignores discounts, idle nights that a cloud could switch off, licences and the time to build. Changing one assumption at a time also misses combinations. Use it to find out what to measure, not to sign a contract.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-25
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [AWS Well-Architected: cost optimization pillar](https://docs.aws.amazon.com/wellarchitected/latest/cost-optimization-pillar/welcome.html)
- [AWS Prescriptive Guidance: migrating in waves](https://docs.aws.amazon.com/prescriptive-guidance/latest/large-migration-portfolio-playbook/introduction.html)
- [Google SRE book: software engineering for capacity planning](https://sre.google/sre-book/software-engineering-in-sre/)
- [DuckDB: PIVOT](https://duckdb.org/docs/stable/sql/statements/pivot)
