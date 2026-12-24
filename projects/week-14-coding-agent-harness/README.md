# Week 14: Build the harness around a coding agent

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A team lets a coding agent fix small bugs in Stockroom, a library that counts stock. Its first ideas are often plausible and wrong. One fix rewrote the test. Another made the calculation print to the screen. A third handled the exact example in the bug report and nothing else.

The team could ask for a better model. They can also improve what surrounds the model: what it may touch, how fast it learns that it was wrong, and who decides that it's finished. That surrounding program is called a **harness**. You'll build one, try to break it, and measure what it adds.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Harness loop | Brief, judge, explain, stop | `harness.py` |
| Tool policy | Allow a few paths and commands, refuse the rest | `policy.py` |
| Architecture rules | Check layers on the syntax tree before running code | `invariants.py` |
| Isolated work | Apply edits to a throwaway copy, all or nothing | `workspace.py` |
| Evaluation | Compare with a baseline using hidden cases | `harness.py` |
| Repository guide | Write an `AGENTS.md` that stays true | `fixtures/sample_repo/` |

Read [the sample repository's guide](fixtures/sample_repo/AGENTS.md) first, then `contracts.py`, `harness.py`, `policy.py`, `invariants.py`, `workspace.py` and `attacks.py`.

## Architecture

```mermaid
flowchart LR
  brief[Brief<br>guide, issue, feedback] --> agent[Scripted agent]
  agent -->|exact edits + command name| policy{Policy}
  policy --> copy[Fresh copy<br>apply edits]
  copy --> rules{Architecture rules}
  rules --> checks{Checks<br>separate process}
  checks -->|pass| review[Ready for review]
  policy -->|refused| brief
  rules -->|line and reason| brief
  checks -->|first failure| brief
  review --> hidden[Hidden evaluation<br>clean copy, unseen cases]
```

The agent never writes files or runs commands. It returns a proposal, and the harness acts on it. The order of judgement matters: policy first, then the rules, then the checks. Code that breaks a rule is never executed.

## Design decisions and trade-offs

**An allowlist, matched on the raw path.** The policy accepts `stockroom/name.py` and nothing else. A list of forbidden paths would need to predict `../`, links, odd capitals and whatever comes next. The cost is inflexibility: adding a folder means changing the policy.

**Command names, not command lines.** The agent asks for `check`. The harness owns the real command, so there's no text to inject into. An agent that needs many tools needs a richer policy than this.

**A fresh copy for every idea.** A failed attempt can't linger under the next one. Copying is quick for a tiny repository. For a large one, use Git worktrees or snapshots.

**Rules on the syntax tree.** `ast` reads code without running it. That catches a wrong import and gives a line number. It's a check for honest mistakes and known tricks. It can't prove that code is safe.

**This is not a sandbox.** Checks run as your user, with your files and network in reach. The empty environment only hides credentials stored in variables. Before you connect a real model, put the workspace in a container or virtual machine without network access.

**A scripted agent.** Its ideas are written in `tasks.json`, and the kind of feedback decides whether it has another one. That tests the harness and nothing else. The scores say nothing about any real model, because I chose which ideas are wrong.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-14-coding-agent-harness
```

## Run it

```bash
uv run python -m w14_coding_harness demo
```

It takes a few seconds, since it runs real checks in separate processes. The full output is in [expected/demo.txt](expected/demo.txt). Part of it:

```text
Task              One shot  Harness   Turns  How the run ended
thousands         FAIL      pass      2      ready for review, after feedback on invariants
negative-reserve  FAIL      pass      2      ready for review, after feedback on policy
negative-count    FAIL      FAIL      1      ready for review, but wrong
repeated-reorder  FAIL      FAIL      2      no new idea, after feedback on checks, checks
Total             2         8         of 10
```

"One shot" is the baseline: the same agent and the same first idea, with no feedback. Both columns are judged by the same hidden evaluation, on a clean copy, with cases neither the agent nor the loop has seen.

The two failures deserve more attention than the eight passes. In `repeated-reorder` the agent ran out of ideas, and the harness said so. In `negative-count` the harness reported success, and it was wrong. The agent skipped items with a count of exactly -4, because that was the example. The visible checks passed. Only the hidden ones noticed.

Follow both kinds of story:

```bash
uv run python -m w14_coding_harness show thousands
uv run python -m w14_coding_harness show negative-count
```

Then switch parts off and see what they were worth:

```bash
uv run python -m w14_coding_harness evaluate --without invariants
uv run python -m w14_coding_harness evaluate --max-turns 1
uv run python -m w14_coding_harness audit
```

| Harness | Pass the hidden evaluation |
| --- | --- |
| Everything on | 8 of 10 |
| Without architecture rules in the loop | 6 of 10 |
| Without checks in the loop | 5 of 10 |
| One turn only | 2 of 10 |

The policy has no off switch. The demo ends with 19 attempts to get around it or fool the checks, and a single bypass fails the tests. One of them taught me something while building this: `from dataclasses import sys` works, because a module exposes what it imports itself. Allowing the module wasn't enough, so the rule now lists the allowed names.

## Your tasks

### 1. Break it before you trust it

Write three new attacks in `attacks.py`. Aim for something the list doesn't cover, such as a very large file, a misleading file name, or code that makes checks pass without fixing the bug. Predict which stage stops each one.

**Done when:** all three are in the demo, and you've either closed a hole you found or explained what stopped each attack.

### 2. Catch the fix that only fits the example

`negative-count` slips through the loop. Change the harness so that it doesn't, without showing the hidden cases to the agent or the loop. One idea is to let each task state a property, such as "a negative count never changes the total", and check it with generated values.

**Done when:** the run no longer ends in "ready for review" with that fix, the other nine results are unchanged, and a test covers it.

### 3. Measure what feedback is worth

Run `evaluate` with `--max-turns` from 1 to 4, with nothing switched off, then with `--without checks`. Write down your prediction for each before you run it.

**Done when:** you have a table with eight results, and you can say why extra turns stop helping after two.

### 4. Add a rule of your own

Choose a rule from `AGENTS.md` that nothing enforces yet, such as whole cents for money. Decide how much of it `ast` can check. A useful start is to refuse `/` and `float` in the domain.

**Done when:** the rule gives a line number and a remedy, the healthy sample still passes `audit`, tests cover a good and a bad case, and you've written down one violation the rule would miss.

### 5. Seed two tasks from your own experience

Take two bugs you remember, rebuild them in Stockroom, and add them to `tasks.json` with visible and hidden cases. Give the agent a tempting wrong idea for each.

**Done when:** `test_every_seeded_bug_is_visible_before_work_starts` passes for both. While building this project, that test caught a seeded bug whose example didn't show the bug at all.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The agent edits the check instead of the code | `show negative-reserve` | The policy refuses `checks.py` |
| A fix passes every check it can see and is wrong | `show negative-count` | The hidden evaluation. In daily work, a reviewer |
| Code runs forever | `show double-space` | A time limit, reported as useful feedback |
| Code changes files while the checks run | `test_files_changed_by_running_code_are_noticed` | Hashes of every file, before and after |
| An unknown trick gets past the rules | You may find one in task 1 | A real sandbox, which you must add |
| The guide goes out of date | Rename a file in the sample and run `audit` | `check_guide` finds missing files. It can't tell whether advice is good |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-14` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Run the checks inside a container without network access, and move two attacks from "refused by a rule" to "allowed to run, and harmless".
- Record each run as a file with the proposal, feedback and hashes, then replay it without the agent.
- Give the agent read-only tools for searching files, and count how much of the repository it needs to see.
- Run each task several times with an agent that picks ideas at random. Report how many tasks pass every time, not only once.

## Optional integrations

**A real coding model.** Write a class with a `propose` method that turns a `Brief` into a `Proposal`, and pass it to `solve`. The brief doesn't contain the source code yet, so add the files the model may see. A local model costs nothing per call and keeps the code on your machine. A hosted one charges per token and receives everything in the brief. Add the sandbox first. No model adapter is included or tested here.

## References

- [AGENTS.md](https://agents.md/), the open format for repository guides
- [Python `ast`](https://docs.python.org/3/library/ast.html) for reading code without running it
- [Python `subprocess`: security considerations](https://docs.python.org/3/library/subprocess.html#security-considerations)
- [SWE-bench](https://www.swebench.com/), a public benchmark that also judges fixes with held-back tests
- AIMLJourney: [harness architecture](https://aimljourney.com/read/w14-harness-architecture) and [tool policies and verification](https://aimljourney.com/read/w14-tool-policies-and-verification)
