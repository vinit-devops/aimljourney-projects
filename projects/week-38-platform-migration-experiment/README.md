# Week 38: Migrate a platform and let evidence decide

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12, uv and basic statistics

## The problem

Brightwell Appliances, an invented manufacturer, sends 40,000 support tickets a month through a small routing library. Version 1 looks for the first matching word. Version 2 weighs all words and says how sure it is. Many internal services call version 1.

The last migration went badly. The new release was called 1.5, although it renamed a function, and services broke overnight. Someone watched the experiment every morning and declared victory on the first good day. Two weeks later it turned out that tickets about smoking devices had been landing in the billing queue. The average had improved, so nobody looked further.

You'll run this migration again: with an honest version number, a bridge for old callers, a rollout that can stop itself, and documents that show the evidence.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Semantic versioning | Work out the version number from the interface | `semver.py` |
| Deprecation | Keep an old interface alive and count who still uses it | `compat.py` |
| Shadow and canary | Try a version without risk, then with a little | `rollout.py` |
| Sequential testing | Look at results every day without fooling yourself | `sequential.py` |
| Policy updates | Learn from feedback, and test on tickets from later | `learning.py` |
| RFC, ADR and ROI | Turn measurements into a decision others can check | `documents.py` |

## Architecture

```mermaid
flowchart LR
  v1[router_v1] --> checker[semver.py<br>compare interfaces]
  v2[router_v2] --> checker
  old[Old callers] --> shim[compat.py<br>v1 interface, warnings] --> v2
  tickets[Tickets] --> shadow[Shadow<br>both answer, v1 counts]
  shadow --> canary[Canary<br>5%, 25%, 50%]
  canary -->|harm or crashes| back[Rollback]
  canary -->|limits inside margins| promote[Promote]
  feedback[Later feedback] --> learning[learning.py<br>held-out gate]
  promote --> docs[RFC and ADRs]
  learning --> docs
```

**Shadow** means that the new version sees real tickets and its answers are only recorded. A **canary** gives a small share of real users the new answers. A **guardrail** is a limit that stops the rollout, whatever the main number says.

## Design decisions and trade-offs

**Let a program choose the version number.** The checker compares function names, parameters and types. A renamed parameter is a breaking change even if every test passes, because callers may use the name. It can't see changed behaviour. `route("refund late courier")` gives another answer in version 2 with a perfectly compatible shim. A test records that difference so nobody is surprised.

**A shim, for a limited time.** Old callers keep their interface and get version 2's answers. It costs one more thing to maintain, so it warns, counts its callers and has an end date.

**An interval made for looking often.** An ordinary 95% interval assumes one look at a moment fixed in advance. If you check every day and stop at the first clear result, you give chance many opportunities. The interval here holds for all looks together. It is wider, so you pay with traffic. If you're able to wait for a fixed date and not touch anything before, the ordinary one needs fewer tickets.

**Safety is judged alone.** Safety tickets are 6% of the traffic. A harm there almost disappears in the average. Harm can end the canary at any stage, while success has to wait for the last one.

**"Hold" is an answer.** Too little evidence for either decision is reported as such. The margins are fixed before the start: at most 1 more misrouted ticket in 100 overall, and 5 in 100 for safety. Moving them after seeing the numbers would defeat the purpose.

**When this would be wrong.** With three callers in one repository, change them all in one commit. With 200 tickets a week, a canary with statistics would take years. Use shadow traffic and let people review the differences.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-38-platform-migration-experiment
```

## Run it

```bash
uv run python -m w38_migration demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The canary is the heart of it:

```text
  harmful: rollback after 8750 tickets, 2308 on the new version
    because more safety tickets go to the wrong queue
    wrong queue, all      -5.3%  [-9.2%, -1.3%]
    wrong queue, safety  +20.9%  [+0.1%, +41.6%]
  good: promote after 72750 tickets, 34280 on the new version
    because both upper limits are inside the margins
```

The harmful version is better on average, with an interval to prove it. The separate look at safety stops it.

**What is invented here.** I generated the tickets and their right answers, and I designed the harmful version to fail on safety words. The library, the assignment, the statistics and the decisions are real code working on those tickets. The right answer is known at once, whereas in practice you learn it days later, when a ticket has been forwarded. Latency isn't measured.

**A result I didn't expect.** My first run had 30,000 tickets, and the good version ended with "hold". So did a run with 60,000. The average was clear, but there were too few safety tickets to rule out a 5% harm. I left the margins alone and gave the demo up to 120,000 tickets, three months of this company's traffic. The commands below show how much luck is involved with less:

```bash
uv run python -m w38_migration canary --variant good --tickets 30000 --seed 29 --repeat 10
uv run python -m w38_migration canary --variant harmful --tickets 20000 --seed 1 --repeat 5
uv run python -m w38_migration peek --looks 1,10,100
```

The first gives 7 promotions and 3 holds. In the last one, two identical versions are compared 500 times. With 100 looks, the ordinary interval announces a difference in 35% of the cases.

Then print the documents:

```bash
uv run python -m w38_migration rfc
uv run python -m w38_migration adrs
```

Read the business case critically. The likely case pays back after 10.7 months. The cautious one doesn't within the year. Both rest on example prices in `fixtures/business_case.json`.

## Your tasks

### 1. Plan the traffic before the rollout

Run the good version with 15,000, 30,000 and 60,000 tickets, ten seeds each. Predict the number of promotions first. Then estimate how many safety tickets you need for a margin of 5%.

**Done when:** you have a table with predictions and results, and you can tell a manager how many weeks the canary needs and why.

### 2. Teach the checker about renames

The checker reports a rename as one lost and one gained parameter. Report it as a single finding if the position and type stayed the same. It must still count as major.

**Done when:** new cases in `test_checker_finds_the_required_bump` pass, and a real rename from another library you use is recognized too.

### 3. Hide a harm of your own

Add a variant to `VARIANTS` that hurts a different small group, such as very short tickets. Run the canary. Does it get promoted?

**Done when:** your variant has been promoted once, you've added a guardrail that stops it, and the good version still gets through.

### 4. Peek on purpose

In `Difference.interval`, use the ordinary interval: 1.96 times `scale`, divided by the square root of `count`. Compare version 1 with itself for at least 20 seeds.

**Done when:** you've counted wrong rollbacks for both intervals and the original code is back.

### 5. Defend the RFC

Change three numbers in the business case to ones you believe. Then ask a colleague to argue against the migration for ten minutes.

**Done when:** the RFC contains the strongest objection and your answer, and you know at which misroute cost the migration stops paying back within a year.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A breaking change gets a harmless number | `check_release(router_v1, router_v2, "1.4.0", "1.5.0")` | The checker, run before each release |
| Same interface, different answers | `test_known_behaviour_change_is_written_down` | Tests with recorded differences, then the canary |
| The average hides a harmed group | The harmful canary | A separate limit for safety tickets |
| Someone stops on a lucky day | `peek --looks 1,10,100` | The sequential interval |
| The new version crashes | `test_crashing_version_is_stopped_early` | The old version answers, and six crashes end the canary |
| A policy learns the past by heart | "memorize past tickets" in the demo | A gain is needed on later tickets |
| Tickets depend on each other | Not visible here: each ticket has its own sender | Assign and analyze by customer |

In the shadow step, both versions show many different answers, and the harmful one differs on 27% of the safety tickets. That's a hint to read those tickets. Shadow traffic can't say which answer is right.

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-38` also runs every command and compares the saved output. The interval relies on a large-sample approximation. I also compared version 1 with itself 150 times, with 10,000 tickets each. One comparison ended in a wrong rollback, which is inside the 5% the interval allows. To repeat it, run this in the project folder, which takes about half a minute:

```bash
uv run python -c "
from collections import Counter
from w38_migration.rollout import canary
from w38_migration.traffic import control, tickets
runs = (canary(control, control, tickets(10_000, seed)) for seed in range(1000, 1150))
print(Counter(run.decision for run in runs))"
```

## Stretch challenges

- Let the right answer arrive three days late. Find out how many more tickets are exposed to a harmful version before the rollback.
- Migrate the ticket table too: add the confidence column, write both, fill in old rows, switch the reads, then remove the old column.
- After promotion, compare version 2 with itself from last week and raise an alarm when it gets worse slowly.
- Write the message to the teams that call the shim, and plan what happens to the one that never answers.

## Optional integrations

None needed. In production, a feature flag service or a gateway would usually do the assignment, and tools such as Argo Rollouts can shift traffic and roll back on metrics. Running them in a cloud costs money, and hosted flag services may receive user ids. `griffe` can compare the interfaces of Python packages in more depth than this checker.

## References

- [Semantic Versioning 2.0.0](https://semver.org/)
- [Python `warnings`](https://docs.python.org/3/library/warnings.html) on `DeprecationWarning` and who sees it by default
- [Time-uniform, nonparametric, nonasymptotic confidence sequences](https://arxiv.org/abs/1810.08240) by Howard, Ramdas, McAuliffe and Sekhon
- [Google SRE workbook: canarying releases](https://sre.google/workbook/canarying-releases/)
- [Architectural Decision Records](https://adr.github.io/)
- AIMLJourney: [semantic versioning](https://aimljourney.com/read/w38-semantic-versioning) and [data-driven policy updates](https://aimljourney.com/read/w38-data-driven-policy-updates)
