# Check an agent's plan before it runs

**Week 13: Agent skills and protocol interoperability**

## The problem

An agent turns a goal into a list of tasks and says which task needs which. The list reads well. Then a run hangs, because "approve" waits for "publish" and "publish" waits for "approve". Another plan needs a legal check that nobody ever defined.

A good result is a check that runs before the plan does. It says whether the plan can work, how long it must take, what a few workers can do at the same time, and what stops if one task fails.

## What you will learn

- Store a plan as two small tables, and ask questions about it in SQL.
- Find a loop of any length without looping yourself.
- Work out the critical path, the shortest time a plan can take with unlimited workers.
- Schedule tasks for a few workers, and measure how far a quick method is from the best.
- Use a slow, simple method to test a fast, clever one.

## Architecture

```mermaid
flowchart LR
  A[Plans:<br/>tasks and needs] --> R[Reachability] --> V{Can it run?}
  V -- no --> N[Name the loop or<br/>the missing task]
  V -- yes --> C[Critical path] --> S[Schedule for<br/>two workers]
  A --> B[Brute force:<br/>try every order]
  S --> X[Compare]
  V --> X
  B --> X
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Recursive SQL | A graph library | You already write code, or have thousands of tasks |
| "Longest remaining chain first" | An exact solver | A schedule that is 10% shorter is worth a lot of money |
| Brute force as a test | Trust the clever query | Never at first. Drop it only for plans too large to enumerate. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Graph queries, schedule and brute force |

## Set up

You need Docker with Compose v2. The only download is 33 MB. From the repository root:

```sh
sh low-code/lab.sh setup week-13-check             # shows what would be downloaded
sh low-code/lab.sh setup week-13-check --download
```

## Run it

```sh
sh low-code/lab.sh check week-13-check
```

From `expected/plans.csv`, with two workers:

| Plan | Verdict | Critical path | Scheduled | Best possible |
| --- | --- | --- | --- | --- |
| migration | Can run | 16 min | 16 min | 16 min |
| report | Can run | 12 min | 12 min | 12 min |
| research | Can run | 4 min | 8 min | 7 min |
| cleanup | Waits for itself, a loop of four tasks | | | |
| release | Waits for itself: approve and publish | | | |
| handover | Needs a task that does not exist: legal | | | |

`expected/impact.csv` answers a different question: if this task fails, which others can no longer run?

| File | What it is |
| --- | --- |
| `fixtures/tasks.csv`, `needs.csv` | The six plans. Add your own. |
| `settings.csv` | The number of workers |
| `sql/plan.sql` | Reachability, verdicts, critical path, schedule |
| `sql/brute-force.sql` | Every valid order of every plan |

## Experiments

Use `sh low-code/lab.sh run week-13-check` after each change.

### 1. Add workers until it stops helping

Run the lab with 1, 2 and 3 workers in `settings.csv` and note the scheduled minutes.

**Done when:** you have a table with research at 13, 8 and 6 minutes and migration at 19, 16 and 16, and can say which number on this page told you in advance that a third worker would not help migration.

### 2. Repair a plan

In `fixtures/needs.csv`, delete the one line that makes the release plan impossible.

**Done when:** the release plan can run in 10 minutes, you can defend why that line was the wrong one rather than the other half of the loop, and check 1 still passes.

### 3. Beat the quick schedule by hand

The research plan takes 8 minutes, but 7 is possible. Its tasks take 3, 3, 2, 2 and 2 minutes, and a final one takes 1. Find an assignment for two workers that needs 7.

**Done when:** you have the assignment, and you can explain which early choice of the "longest first" rule makes 7 impossible.

### 4. Find the limit of brute force

Add two more independent 2-minute tasks to the research plan: a line each in `tasks.csv`, and a line each in `needs.csv` that makes `join` need them. Read the number of valid orders in `out/plans.csv`.

**Done when:** you have seen 120 orders become 5,040, can predict the number for one more task (40,320), and can say why brute force belongs in the test and not in the product.

## Failure modes

```sh
sh low-code/lab.sh break week-13-check cycle-check-looks-one-step
sh low-code/lab.sh break week-13-check schedule-ignores-dependencies
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `cycle-check-looks-one-step` | The two-task loop is found, the four-task loop is not, so the cleanup plan is called runnable | Brute force finds no valid order for it, and none of its tasks can be scheduled |
| `schedule-ignores-dependencies` | Tasks start before their inputs exist and the schedule looks faster | It is faster than the critical path, which is impossible |

## Verify your work

- `sh low-code/lab.sh check week-13-check` ends with "all checks passed".
- Draw one plan on paper and find its critical path without the lab.
- For a plan of your own, predict the verdict before you run it.

## What is real and what is simulated

**Real:** every query, the schedules and the brute-force comparison.

**Simulated:** the plans. They were written by hand to contain typical mistakes. Durations are exact here. Real tasks vary, so a real schedule needs slack and has to be recomputed when a task runs late.

The check proves that a plan is consistent. It can't tell whether the tasks are the right ones.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All data is made up.

```sh
sh low-code/lab.sh stop week-13-check
```

This removes the container and the scratch files. The downloaded image stays.

## References

- [DuckDB: recursive queries](https://duckdb.org/docs/stable/sql/query_syntax/with)
- [DuckDB: window functions](https://duckdb.org/docs/stable/sql/functions/window_functions)
- [PostgreSQL: recursive queries and cycle detection](https://www.postgresql.org/docs/17/queries-with.html), a clear explanation that also applies here
