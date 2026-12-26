# Build a harness around a coding agent

**Week 14: Harness foundations and repository engineering**

## The problem

A coding agent finishes ten small tasks in a shop's code and reports ten successes. Six of them are wrong. In one it changed the test instead of the code. In another the code works, but the screen now reads the database directly, which the team has forbidden for good reasons.

Better instructions help a little. What helps more is the harness, everything around the agent that decides what it may do, tells it what went wrong, and stops it when it isn't getting anywhere.

## What you will learn

- Allow a short list of commands and folders, and refuse everything else.
- Turn an architecture rule into an automatic check.
- Send test failures back to the agent, and limit how often it may try again.
- Measure a harness with tests that nobody inside it has seen.
- Test the rules themselves.

## Architecture

```mermaid
flowchart LR
  A[Scripted agent] -- command<br/>and files --> P{Policy:<br/>allowed?}
  P -- no, with reason --> L{Attempts left?}
  P -- yes --> C[Fresh copy<br/>of the app] --> T{Visible tests<br/>pass?}
  T -- no, with message --> L
  L -- yes --> A
  L -- no --> H[Give it to a person]
  T -- yes --> K[Accept]
  K --> E[Hidden tests<br/>grade the result]
  H --> E
```

The agent never runs anything. It names a command, and the harness has exactly one program to start: one test file, for at most five seconds, in a copy of the app, without write access.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| List what is allowed | List what is forbidden | Never for commands. There is always one more way to write a dangerous one. |
| Three attempts | Try until the tests pass | Attempts are nearly free and the tests are very strong |
| Layer rule in the policy | Layer rule in a code review | The rule has many exceptions that need judgement |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Open Policy Agent](https://www.openpolicyagent.org/docs) | 1.23.3 | Apache-2.0 | The rules, and tests for the rules |
| [Node.js](https://nodejs.org/en/about) | 22 | MIT | The small app, its tests and the harness |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Comparing the results |

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-14             # shows what would be downloaded, and how large it is
sh low-code/lab.sh setup week-14 --download
```

## Run it

```sh
sh low-code/lab.sh check week-14
```

From `expected/summary.csv`:

| | Accepted | Right | Wrong | Given to a person | Attempts |
| --- | --- | --- | --- | --- | --- |
| Without harness | 10 | 4 | 6 | 0 | 10 |
| With harness | 9 | 8 | 1 | 1 | 19 |

"Right" means that the change passes the visible tests, the hidden tests and the app's old tests. `expected/feedback.csv` shows what the agent was told after each failed attempt.

| File | What it is |
| --- | --- |
| `app/` | A tiny shop with three layers and its tests |
| `agent/attempts.json` | What the scripted agent proposes for each task |
| `policy/rules.json` | Allowed commands, folders and imports |
| `policy/agent.rego`, `agent_test.rego` | The rules and their tests |
| `evaluation/visible`, `evaluation/hidden` | Tests the agent sees, and tests it doesn't |

## Experiments

Use `sh low-code/lab.sh run week-14` after each change.

### 1. Save money on attempts

Set `max_attempts` to 2 in `settings.json`.

**Done when:** you have the numbers for 2 and 3 attempts side by side, can name the task that is lost, and can say how expensive one attempt may be before two is the better choice.

### 2. Loosen a rule

In `policy/rules.json`, let the `ui` layer import from `data`.

**Done when:** you have seen that the lab stops before the agent even starts, you know which file stopped it, and you can explain why rules need tests of their own.

### 3. Close the gap that the hidden tests found

Task T09 is accepted but wrong: the agent wrote an answer for exactly the example it could see. Add a second example to `evaluation/visible/T09.test.mjs`, such as `same(withTax(3.5), 4.17);`.

**Done when:** T09 goes to a person instead of being accepted, you can explain why check 7 now fails, and you know why you must write a new hidden example now.

### 4. Put a price on the harness

In `sql/report.sql`, find the query for `out/summary.csv` and add a column called `cost`. Assume $0.40 per attempt, $25 for a wrong change that was accepted and $10 for each task that a person takes over.

**Done when:** you get $42.60 with the harness and $154 without it, and you know which of the three prices would have to change most before the harness stops paying off. Then ask what else the harness costs that this table leaves out.

## Failure modes

```sh
sh low-code/lab.sh break week-14 no-policy
sh low-code/lab.sh break week-14 agent-grades-itself
sh low-code/lab.sh break week-14 no-repair-limit
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-policy` | A changed test, a forbidden import and a download command get through | Three checks that look at the result, not at the policy |
| `agent-grades-itself` | Every first answer that follows the rules is accepted | The hidden tests |
| `no-repair-limit` | Task T05 uses 12 attempts and is no nearer to an answer | The number of attempts |

With `no-policy`, the summary hardly changes. The hidden tests don't notice the forbidden import, because the code works. Tests can't replace rules.

## Verify your work

- `sh low-code/lab.sh check week-14` ends with "all checks passed".
- You can say for each of tasks T03 to T10 which part of the harness reacted.
- You have added one rule to `policy/agent.rego` together with a test that fails without it.

## What is real and what is simulated

**Real:** the policy engine, the tests, the test runs in separate copies, the limit and the grading.

**Simulated:** the agent. Its attempts were written by hand, and the mistakes were chosen to show each part of the harness. So "8 instead of 4" is a property of this script, not a measurement of any coding agent. A command such as `curl` is never run in this lab, even when the policy is off.

The test program has limited rights through Node's permission model and the lab's network has no internet. That is good practice, but it is not a full sandbox for hostile code. For a real agent, use a separate virtual machine or container for each task, without credentials.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All data is made up.

```sh
sh low-code/lab.sh stop week-14
```

This removes the containers and the scratch files. Downloaded images stay.

## References

- [Open Policy Agent: testing policies](https://www.openpolicyagent.org/docs/policy-testing)
- [Node.js: test runner](https://nodejs.org/docs/latest-v22.x/api/test.html)
- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
