# Week 28: Write an AI product RFC that can be tested

**Level:** advanced · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A product team wants an assistant that answers customers' questions about their contracts. The first proposal reads well. It says replies should feel natural, 99.5% of questions should end correctly and a person should look at 10% or more. Everybody nods.

Those two numbers can't both be true. Nobody notices, because nobody adds them up. The sample of 40 questions can't show 99.5% either. And the only three acceptance tests would pass for almost anything.

An RFC, short for request for comments, is a document that asks colleagues to find such problems before the code exists. In this project the RFC is data as well as text. A linter follows its references and does its arithmetic. Then its acceptance tests run against a small prototype, which is allowed to fail them.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Product requirements | Give each requirement a metric, a limit and a sample | `contracts.py` |
| Persona-driven constraints | Trace each requirement to somebody who needs it | `lint.py` |
| Design alternatives | Reject options for reasons that can be checked | `lint.py` |
| Success metrics | Break a goal into parts and protect it with guardrails | `lint.py` |
| Acceptance tests | Run the document's promises against real behaviour | `acceptance.py` |
| Writing the RFC | Produce the text from the same data | `render.py` |

## Architecture

```mermaid
flowchart LR
  file[rfc.json<br>personas, limits, options, risks] --> contracts[contracts.py<br>shape]
  contracts --> lint[lint.py<br>nine rules]
  lint --> problems[problems, with ids]
  contracts --> accept[acceptance.py<br>compute each metric]
  cases[cases.json<br>40 labelled questions] --> prototype[prototype.py<br>rule-based assistant]
  prototype --> accept
  accept --> results[pass or fail per requirement]
  results --> render[render.py<br>Markdown RFC]
  contracts --> render
```

A service level indicator (SLI) is a number with an exact definition, such as "questions with a wrong fact, divided by all questions". Each of the nine requirements in the good RFC names one, a limit for it and the persona or risk behind it.

## Design decisions and trade-offs

**Follow references, don't hunt for words.** Many requirement checkers search for "fast" or "user-friendly". This one never does. A test replaces every requirement text with "Fast, seamless, robust and user-friendly", and the RFC still passes, since the metric, limit and test behind each one are intact. The reverse also holds: a careful sentence without a metric is refused.

**Let the file have gaps.** The schema accepts a requirement with no target. If it refused, you'd get one schema error at a time, and none would say which persona was forgotten. The schema rejects only what can't be interpreted, such as an unknown field or an id used twice.

**Shares that belong together.** Every question ends correctly, wrongly or with an unneeded handover. The RFC declares that these three add up to 1, so the linter can add the minimum limits and find the contradiction in the first draft. It only finds conflicts between numbers you've related to each other.

**Two limits that pull in opposite directions.** Being wrong at most 5% of the time is easy if you pass everything on. Passing on at most 20% is easy if you guess. Together they force an honest middle.

**The prototype is allowed to be bad.** It matches words against three example phrases. That's a rule-based stand-in, and no model is involved. It's here because a requirement only becomes real once something has failed it.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-28-ai-product-rfc-kit
```

## Run it

```bash
uv run python -m w28_product_rfc demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The first draft is rejected with 22 problems. These two are easy to miss when reading:

```text
impossible    R2                      one case in 40 is already 2.5%, so 99.5% needs at least 200 cases
conflict      R2, R3                  correct + handed_over would need 110% of all cases
```

The first draft also passes all three of its own acceptance tests. That says a lot about the tests.

The rewritten RFC has no problems, and the prototype meets it, narrowly: 80% correct where 80% is needed, and 5% wrong where 5% is allowed. One more bad answer would fail it. With 40 questions, the true share of correct answers could plausibly lie anywhere between about 65% and 90%. I also invented the questions and their labels, so this is a demonstration of the method and not evidence about real customers.

```bash
uv run python -m w28_product_rfc lint fixtures/rfc-weak.json
uv run python -m w28_product_rfc lint fixtures/rfc-good.json
uv run python -m w28_product_rfc accept --confidence 0.45
uv run python -m w28_product_rfc render
```

`lint` exits with code 1 when it finds problems, and `accept` does the same when a test fails. Both can run in a pipeline.

## Your tasks

### 1. Repair the first draft

Copy `fixtures/rfc-weak.json` to `my-rfc.json` and fix it without looking at the good version. Fix one kind of problem at a time and run `lint` after each.

**Done when:** `lint my-rfc.json` exits with 0, and you can name one problem you fixed by changing your mind instead of adding a field.

### 2. Choose the confidence limit honestly

The table at the end of the demo shows that 0.15 beats the default of 0.3. But choosing the limit on the same questions that test it is marking your own homework. Write 20 new questions, ideally with somebody who hasn't seen the example phrases, and predict which limit will win.

**Done when:** you have the results for five limits on the new questions, and can say whether 0.15 still wins.

### 3. Add a rule

Ideas: a risk whose signal has no limit in any requirement, a persona whose constraints are all served by a single requirement, or a chosen option without an estimate for some limited metric. Pick one that would have caught a mistake you've really seen.

**Done when:** the rule has a one-line message that says what to do, a test that breaks the good RFC in exactly one place, and no complaint about the unchanged good RFC.

### 4. Improve the prototype without moving the goalposts

Two answers are wrong, and one of them confuses an appointment with a contract. Change `prototype.py` to do better. Don't touch the limits or the labels.

**Done when:** `accept` passes with at least 85% correct, no requirement that passed before now fails, and your 20 questions from task 2 improve too.

### 5. Write one for your own idea

Three personas, eight requirements, two serious alternatives. One of the alternatives has to work without AI.

**Done when:** `lint` accepts it, `render` produces a text a colleague can read in ten minutes, and that colleague has found something the linter couldn't.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A requirement nobody can check | R1 in the weak draft | No metric, no pass |
| A target the sample can't show | R2 in the weak draft | The size of one case is compared with the slack |
| The sentence says 95%, the data says 90% | R4 in the weak draft | Numbers in the text must include the target |
| The test is looser than the requirement | T2 in the weak draft | Both limits are compared |
| An alternative made up to lose | "Do nothing" in the weak draft | Every option needs estimates, and the cited miss must be real |
| A metric in a test that nobody computes | Rename one in an acceptance test | It fails instead of vanishing |
| The numbers are consistent and wrong | Change an estimate in the good RFC | Nothing here can. That's what reviewers are for |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-28` runs the tests, every command above and the comparison with the saved output. Fifteen of the tests each break the good RFC in one place and check that the right message appears. Another uses a deliberately careless assistant to prove that the leak check can fail.

## Stretch challenges

- Add a confidence interval to each share, and require the whole interval to meet the limit. See how many questions that takes.
- Compare two versions of an RFC and list which promises got weaker.
- Give each requirement a cost, and find the most expensive one that no persona would miss.
- Replace the prototype with a real model behind the same `reply` method and keep the acceptance tests unchanged.

## Optional integrations

None needed. If you try a hosted model for the last challenge, it charges per token and receives the questions and contract fields you send, so stay with the invented ones. A local model keeps them on your machine.

## References

- [Google SRE Book: service level objectives](https://sre.google/sre-book/service-level-objectives/) on SLIs and choosing targets
- [Google PAIR Guidebook](https://pair.withgoogle.com/guidebook/) on designing AI products around people
- [Rust RFC process](https://github.com/rust-lang/rfcs), an open archive of real proposals and the arguments about them
- [Architectural Decision Records](https://adr.github.io/) for keeping the outcome
- AIMLJourney: [AI product requirements](https://aimljourney.com/read/w28-ai-product-requirements) and [writing an RFC](https://aimljourney.com/read/w28-writing-an-rfc)
