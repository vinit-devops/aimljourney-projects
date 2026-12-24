# Week 13: Answer hard questions about an agent's plan

**Level:** intermediate · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A reporting agent splits its work into 12 tasks. Some depend on others, some could run side by side, and it often takes longer than anyone expects. When a task fails, the team argues about what else is ruined. When somebody adds a dependency, the agent sometimes hangs, because two tasks are waiting for each other.

These are old questions with exact answers. A plan is a **graph**: tasks are the nodes, and "must finish before" is an **edge** between two of them. You'll answer seven questions about a plan with small graph algorithms, and check every algorithm against a slow method that is obviously right.

## What you will learn

| Question | Algorithm | Where |
| --- | --- | --- |
| In which order can the tasks run? | Topological sort (Kahn) | `order.py` |
| Why can this plan never start? | Cycle search, depth first | `walk.py` |
| Which tasks decide the finish time? | Critical path | `schedule.py` |
| Who does what with only two workers? | List scheduling with a priority queue | `schedule.py` |
| What does this failure block? | Reachability | `walk.py` |
| Where can a review not be bypassed? | Checkpoints in one pass | `order.py` |
| Which route is cheapest within a time limit? | Dijkstra with a second measure | `route.py` |

Read the files in this order: `plan.py`, `walk.py`, `order.py`, `schedule.py`, `route.py`, `scale.py`.

## Architecture

```mermaid
flowchart LR
  file[plan.json] --> builder[PlanBuilder<br>checks names and durations]
  builder --> plan[Plan<br>needs and unlocks]
  plan --> order[order.py]
  plan --> walk[walk.py<br>one walk, many visitors]
  walk --> order
  order --> schedule[schedule.py<br>one scheduler, many rules]
  rules[Strategies] --> schedule
  routes[routes.json] --> route[route.py]
```

Three design patterns appear where they remove duplication. The **builder** collects tasks in any order and checks the plan once, because a task may name one that comes later. The **visitor** lets one depth-first walk serve both the cycle search and reachability. The **strategy** is a plain function that ranks tasks, so the scheduler doesn't care which rule you choose.

## Design decisions and trade-offs

**Store edges in both directions.** `needs` and `unlocks` hold the same facts twice. That costs memory and makes "what comes next?" and "what came before?" equally quick. A matrix would answer "is there an edge?" faster, and it takes space for every pair of tasks. Agent plans have few edges, so lists fit better.

**No recursion.** A recursive walk is shorter, but Python stops at a depth of about 1,000 by default. The walk keeps its own stack, and a test runs a chain of 5,000 tasks.

**A quick rule for schedules.** Finding the shortest schedule for a limited number of workers is NP-hard, which means no known method stays fast as plans grow. The scheduler never leaves a worker idle while a task is ready. Any such rule is proven to take at most 2 − 1/m times the best possible time with m workers. For eight tasks or fewer, `best_schedule` tries every order, so you can see the gap.

**Count steps, not seconds.** Timings change with the machine and its mood. A counter of tasks and edges looked at doesn't. It leaves out some real work: heap operations take slightly longer as the heap grows, and copying a route takes longer as it lengthens.

**When not to use this.** If your agent runs three steps in a fixed order, write three lines of code. For plans that must survive a restart, use a workflow engine and keep these functions for analysis.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-13-agent-graph-toolkit
```

## Run it

```bash
uv run python -m w13_graph_toolkit demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The durations are invented. Here is the scheduling part:

```text
4. Schedules with limited workers
   1 worker(s): longest-chain 44, longest-task 44, shortest-task 44
   2 worker(s): longest-chain 29, longest-task 29, shortest-task 32
   3 worker(s): longest-chain 29, longest-task 29, shortest-task 29
   4 worker(s): longest-chain 29, longest-task 29, shortest-task 29
   Five small tasks, 2 workers: longest-chain 7, best possible 6
```

The critical path takes 29 minutes, so no number of workers can beat 29. Two are enough here, if you start the right tasks first. A third and a fourth add nothing. The last line is a warning: on five independent tasks, the usual rule takes 7 minutes where 6 is possible.

Look at the details, then change the conditions:

```bash
uv run python -m w13_graph_toolkit schedule --workers 2 --rule shortest-task
uv run python -m w13_graph_toolkit impact outline
uv run python -m w13_graph_toolkit route 2000,1000,800
uv run python -m w13_graph_toolkit scale --sizes 100,200,400,800
```

The last command checks the theory. V is the number of tasks and E the number of edges:

| Function | Expected growth | Counted at 100 tasks | At 800 tasks |
| --- | --- | --- | --- |
| `topological_order` | V + E | 296 | 2,399 |
| `critical_path` | V + E | 592 | 4,798 |
| `checkpoints` | V + E | 1,005 | 8,902 |
| `rescanning_order` | V × (V + E) at worst | 15,074 | 962,791 |

Eight times the tasks means about eight times the steps for the first three, and 64 times for the one that scans the plan again after every task.

Route search is different. On an ordinary graph it's quick. The generated "ladder" gives each stop a cheap slow way and a dear fast way, and every mix of them is worth keeping. From 4 to 12 rungs, the steps go from 93 to 24,573. That's exponential growth, and a time limit on real routes doesn't rule it out.

## Your tasks

### 1. Shorten the plan

Copy `fixtures/plan.json` to `my-plan.json`. You may make one task three minutes faster. Predict which choice helps most with two workers, then test it by putting `--plan my-plan.json` before `schedule`. Also try a task that isn't on the critical path.

**Done when:** you have a table with at least four choices and their finish times, and you can explain one that changed nothing.

### 2. Add a scheduling rule

Write a strategy that starts the task with the most later tasks blocked behind it. Register it in `STRATEGIES`.

**Done when:** the existing property tests pass with your rule included, and you've found one plan where it beats `longest-chain` or shown that none of 200 random plans does.

### 3. Find the single points of failure

Write a function that ranks tasks by how much work is lost if they fail: the minutes of every blocked task, plus the minutes already spent on everything it needed. Use `blast_radius` and `upstream`.

**Done when:** a test compares it with a brute-force version on random plans, and you know which task in the sample plan ranks first.

### 4. Test a complexity claim of your own

Your ranking from task 3 calls a walk for every task. Predict how its counted steps grow when the plan doubles. Then add a column to `scale` and measure.

**Done when:** the table shows sizes 100, 200, 400 and 800, and your written prediction is next to the result, right or wrong.

### 5. Tame the route search

Limit each stop to the best k partial routes, with k as a parameter. Compare the answers with the exact ones.

**Done when:** the 12-rung ladder takes fewer than 1,000 steps for some k, a test shows a case where the limited search returns no route although one exists, and you can say when that would be acceptable.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Two tasks wait for each other forever | Add `"needs": ["outline"]` to "search web" | `CycleError` names the loop before anything starts |
| A misspelled need is ignored | Rename one entry in `needs` | The builder rejects unknown names |
| Durations are wrong, so the path is wrong | Double one estimate and compare | Nothing here. Use measured times and update them |
| A quick rule is taken for the best answer | The five-task example | The bound, and exhaustive search for small plans |
| Cheap routes miss the time limit | `route` with 800 | The search returns nothing, and you decide what to do |
| Route search takes too long | The ladder in `scale` | Nothing by default. Task 5 adds a limit |

## Verify your work

```bash
uv run pytest tests
```

Hypothesis generates small random plans and compares each algorithm with brute force: every order, every path, every schedule. Then, from the repository root, `uv run python tools/validate.py week-13-agent-graph` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Give tasks a chance of failure and retry them. Simulate the finish time and compare it with the critical path.
- Give workers different skills, so that only some can run a task.
- Replan while running: when a task fails, reschedule only what is still possible.
- Find articulation points, the nodes whose loss splits an undirected graph, for a map of services. Write it as a visitor.

## Optional integrations

None needed. Python's own `graphlib.TopologicalSorter` gives you ordering and ready sets, and NetworkX has most of these algorithms ready-made. NetworkX isn't in this repository's dependencies. Both run locally, are free and send nothing anywhere. Use them in production and keep your version for understanding what they do.

## References

- [Python `graphlib`](https://docs.python.org/3/library/graphlib.html), topological sorting in the standard library
- [Python `heapq`](https://docs.python.org/3/library/heapq.html), the priority queue used for schedules and routes
- [NetworkX: directed acyclic graphs](https://networkx.org/documentation/stable/reference/algorithms/dag.html) for tested versions of these algorithms
- [Bounds on Multiprocessing Timing Anomalies](https://doi.org/10.1137/0117039) by R. L. Graham, the source of the scheduling bound
- AIMLJourney: [graph data structures](https://aimljourney.com/read/w13-graph-data-structures) and [design patterns for agents](https://aimljourney.com/read/w13-design-patterns-for-agents)
