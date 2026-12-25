# Week 25: Defend five AI system designs with numbers

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

You are asked to design a support assistant in 45 minutes. You talk about retrieval, guardrails, caching and observability. All the right words come out. Then somebody asks how many requests a second you expect at peak, and why you turned down the agent.

The same thing happens in design reviews at work. A fluent proposal gets waved through, and three months later the bill is twice the budget. Practising alone doesn't help much either, because nobody checks what you said.

This project gives you five cases and a reviewer. You write your answer as a small structured file. The reviewer recomputes your numbers, tests your reasons against the case and tells you which claims don't hold.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Capacity estimation | Get from requests a day to peak rate, tokens a second, storage and cost | `estimate.py` |
| Build versus buy | Compare three-year costs as ranges and find the break-even volume | `tco.py` |
| Migration design | Order moves so that a failure is small and can be undone | `migrate.py` |
| Governance | Say who may approve a system, and when that approval expires | `governance.py` |
| Defending trade-offs | Give reasons that survive being checked | `review.py` |

Read `contracts.py` first, then the files in the table from top to bottom.

## Architecture

```mermaid
flowchart LR
  cases[cases.json<br>load, limits, options] --> estimate[estimate.py<br>numbers and tipping points]
  answer[your answer.json] --> contracts[contracts.py<br>validate]
  contracts --> review[review.py<br>eight checks]
  estimate --> review
  migrate[migrate.py<br>wave rules] --> review
  governance[governance.py<br>tiers and approvers] --> review
  review --> feedback[score, evidence, feedback]
  tco[tco.py<br>build or buy] --> report[cost ranges]
```

A case holds the load, four or five numeric requirements, three options, a list of systems to migrate and the facts that matter to governance. Your answer names the option, the component that meets each requirement, the requirement that rules out each alternative, what happens when parts fail, and the load at which you'd reopen the decision.

## Design decisions and trade-offs

**Check claims, don't count words.** `answer-weak.json` contains all 18 words on a typical buzzword list. `answer-good.json` contains five. A word counter prefers the weak one. The reviewer reads references instead: does this component exist in the chosen design, does that option really miss that requirement, does the fallback depend on the thing that just broke? You can't get those right by sounding right.

**Prose is never scored.** The `because` and `summary` fields are for a human. A program that graded them would have to guess, and you'd learn to write for the program. The cost is that a silly explanation with a correct reference still gets full marks.

**Pass every requirement, then compare cost.** The same rule as in week 1. It keeps a cheap option from buying its way past a quality failure. In a real review some limits are softer than they look, and asking which ones is part of the job.

**Ranges for money, single numbers for load.** Load estimates only need to be right within a factor of two, so the reviewer accepts anything within 25% of its own arithmetic. A build-or-buy decision depends on overruns, so each cost is a low, a likely and a high value, sampled 4,000 times from a triangular distribution.

**A trigger instead of a promise to revisit.** "We'll review this later" never happens. The reviewer searches for the load at which your design first breaks a requirement. A trigger scores full marks if it fires between 60% and 100% of that point. The 60% is my choice of a sensible warning time, so change it if your team needs longer to react.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-25-architecture-case-reviews
```

## Run it

```bash
uv run python -m w25_case_reviews demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Look at the two reviews at the end. The good answer scores 94%, not 100%: one of its failure plans has a signal with no threshold, so nobody could build an alert from it. The weak one scores 6%, and its first finding is a classic:

```text
peak_qps is 0.46, the case gives 1.852: that is the average, not the peak
```

I wrote both sample answers and made the weak one weak on purpose. They show how the checks behave. They don't prove that the score predicts how a real interviewer would judge you.

Now read a case, compare costs at another volume, and review the samples on their own:

```bash
uv run python -m w25_case_reviews case refund-agent
uv run python -m w25_case_reviews tco --cases 80000 --months 36
uv run python -m w25_case_reviews review fixtures/answer-good.json
uv run python -m w25_case_reviews review fixtures/answer-weak.json
```

The last command exits with code 1 because the answer is below the 75% pass mark. All loads, prices, quality figures and cost ranges are invented. Latency and quality are facts given by the case, not something this project measured.

## Your tasks

### 1. Answer a case cold

Print a blank answer and save it as `my-answer.json`. Give yourself 45 minutes. Don't run the `case` command, because it shows which options fail. Read the case in `fixtures/cases.json` instead.

```bash
uv run python -m w25_case_reviews template refund-agent
```

**Done when:** `review my-answer.json` scores 75% or more, and you've written down the first thing the reviewer caught that you'd have missed.

### 2. Find where building wins

At 30,000 cases a month, building is cheaper in 3% of the draws. Predict the volume at which it reaches 50%, then search for it with `tco --cases`. Compare it with the break-even volume in the last line.

**Done when:** you have both volumes and can explain in two sentences why they differ, using the `high` values in `fixtures/tco.json`.

### 3. Break a design with growth

For each case, take the cheapest option that passes and find which load field breaks it soonest, relative to today. `tipping_point` in `estimate.py` does one field at a time. Write a small loop over all four fields and all five cases.

**Done when:** you have a table with one row per case, showing the field, the multiple of today's value and the requirement that fails first.

### 4. Add a check of your own

The reviewer never asks whether a design has too many parts. Add a check that compares the component count of the chosen option with the other passing options. Two cases need care: one where only a single option passes, and `clinic-letters`, where two do.

**Done when:** a test shows your check giving full marks to the option with fewest components and less to another, and the existing tests still pass apart from expected totals you've explained.

### 5. Fool the reviewer

Write an answer that passes and that you'd reject as a colleague. This is easier than it should be, because the prose isn't scored.

**Done when:** you have the file, and either a new structural check that catches it or a paragraph on why only a person can.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Average load used as peak load | Put 0.46 in `peak_qps` | The estimate check recognises the ratio and says so |
| An alternative rejected for a fault it doesn't have | Claim `managed-agent` fails R3 | The reviewer reruns that option and lists what it really misses |
| A fallback that needs the broken part | Add the failed component to `fallback_uses` | The failure check refuses it |
| Everybody moves in the first wave | Put `large-customers` in wave 1 | The 10% pilot limit |
| An approval outlives the system it was given for | Add `acts_alone` to the facts | Approval covers the listed facts and expires |
| The case itself is wrong | Change a quality figure in `cases.json` | Nothing here can. Measure it before you defend it |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-25-architecture` runs the tests, every command above and the comparison with the saved output. The tests include a property check: whatever dependencies the planner is given, the plan it produces passes the same rules used on yours.

## Stretch challenges

- Add a sixth case from your own work, with the names changed. The hardest part is putting a number on each requirement.
- Correlate the cost ranges, so that a late build also has higher upkeep. See what happens to the spread.
- Give two people the same case and compare their answers with their scores. Where the ranking looks wrong, work out which check is missing.
- Extend the planner with a cost for running the old and new systems side by side.

## Optional integrations

None needed. You could ask a model to argue against your answer, which is good practice for the questions that follow a presentation. A hosted model charges per token and receives everything you paste, so use these invented cases and not a real design from work.

## References

- [Google SRE Book: handling overload](https://sre.google/sre-book/handling-overload/) on capacity and what to do when it runs out
- [AWS Well-Architected Framework](https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html) for a longer list of review questions
- [NIST AI Risk Management Framework](https://www.nist.gov/itl/ai-risk-management-framework) on governing and mapping AI risk
- [Python random.triangular](https://docs.python.org/3/library/random.html#random.triangular), the distribution used for cost ranges
- AIMLJourney: [system design interviews](https://aimljourney.com/read/w25-system-design-interviews) and [build versus buy](https://aimljourney.com/read/w25-build-vs-buy)
