# Week 1: Choose an AI architecture you can defend

**Level:** beginner · **Time:** 4 to 6 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An online shop gets 60,000 returns questions a month. Some are general ("What is a restocking fee?"). Some need the returns policy. Others need live order data, or several steps in a row.

The team is split. One person wants to put a prompt in front of a managed model and ship on Friday. Another wants to search the policy first, which is called retrieval-augmented generation (RAG). A third wants an agent that can look up orders. Everyone has an opinion and nobody has written down what "good enough" means.

You'll turn the argument into a decision: write the requirements as numbers, estimate each option against them, and record the choice so somebody can challenge it six months later.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Architecture patterns | Say when each of the three patterns is the simplest one that works | `patterns.py` |
| Quality, latency and cost | Estimate cost and tail latency from tokens, tool calls and turns | `simulate.py` |
| Non-functional requirements | Write requirements a program can check | `decide.py` |
| C4 and ADRs | Produce a container diagram and a decision record | `documents.py` |
| Typed contracts | Reject bad input at the boundary | `contracts.py` |

Read the files in this order: `contracts.py`, `patterns.py`, `simulate.py`, `decide.py`, `documents.py`.

## Architecture

```mermaid
flowchart LR
  brief[brief.json<br>requirements] --> contracts[contracts.py<br>validate]
  questions[questions.json<br>90 synthetic questions] --> contracts
  assumptions[assumptions.json<br>prices, speeds, success rates] --> contracts
  contracts --> simulate[simulate.py<br>measure each pattern]
  patterns[patterns.py<br>direct, rag, agent] --> simulate
  simulate --> decide[decide.py<br>eight checks, then choose]
  decide --> documents[documents.py<br>ADR and C4 diagram]
```

The three patterns are data: which components they need, how many model turns each question type takes, and how many tools they call. That makes them easy to compare and easy to argue with.

## Design decisions and trade-offs

**Pass or fail, then simplest.** A weighted score lets a cheap option buy its way past a quality failure. Here every requirement must pass. Among the options that do, the one with the fewest components wins, because each component is something to secure, monitor and fix at night. A weighted score fits better when nothing is truly mandatory.

**Check the weakest question type, not only the average.** With mostly policy questions, RAG can average over 80% and still fail nearly every account question. The average would hide that from you.

**Estimate before building.** Arithmetic costs an afternoon and a prototype costs weeks. The price is that every number is an assumption. So the assumptions live in one file, the output says "simulated", and a sensitivity table shows which ones the decision depends on.

**Sample latency, don't average it.** Model calls vary, so each one gets a random slow or fast draw from a seeded generator. An agent makes several calls in a row, which is why its p95 is so much worse than its median.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-01-architecture-decision-kit
```

## Run it

```bash
uv run python -m w01_decision_kit demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The important part:

```text
Requirement                   Target        direct           rag         agent
Success rate                  >= 80%        38% NO        65% NO        90% ok
Weakest question type         >= 75%         2% NO         8% NO        82% ok
```

The agent wins, but look at the sensitivity table underneath. If you leave account questions to a human, RAG passes everything with three fewer components. If someone insists on a p95 under 6 seconds, no option passes. Both are conversations to have before writing code.

Now narrow the scope and print the documents:

```bash
uv run python -m w01_decision_kit demo --needs general,policy
uv run python -m w01_decision_kit adr
uv run python -m w01_decision_kit diagram
uv run python -m w01_decision_kit schema
```

Paste the diagram into any Mermaid viewer, or into a GitHub comment, to see it drawn.

## Your tasks

### 1. Find the tipping point

Copy `fixtures/brief.json` to `my-brief.json` and pass it with `--brief my-brief.json`. Lower `max_p95_seconds` in steps of 0.5 until the agent fails. Before each run, write down what you expect.

**Done when:** you can state the lowest p95 target the agent meets, to the nearest half second, and name the question type that causes the slow tail.

### 2. Add a fourth pattern

Many teams send easy questions to RAG and only the hard ones to an agent. Add a `router` pattern in `patterns.py`. It makes one small classification call first, then does the work of `rag` or `agent`. Add its success rates to `assumptions.json`, lowered slightly for the questions the classifier sends the wrong way.

**Done when:** the demo shows four columns, a new test proves the router costs less per question than the agent, and you can explain whether the extra component is worth it.

### 3. Replace an assumption with a measurement

Pick one number from `assumptions.json`, such as `output_tokens_per_second`. Measure it on a model you already have, at least 20 times, and record the median and p95. If you have no model, take published figures from two sources and note how far apart they are.

**Done when:** `assumptions.json` holds your number, its `note` says how you got it, and you know whether the decision changed.

### 4. Write the second ADR

The generated record covers the pattern. Write another by hand, as `adr-2.md`, for a decision this kit cannot make. For example: use a managed model or host one, or where conversation logs are kept and for how long.

**Done when:** it has a context, a decision, at least two rejected options with reasons, and one event that should make the team reopen it.

### 5. Write a brief for your own product

Fill in a brief for something you work on. Every requirement needs a number and a reason somebody could disagree with.

**Done when:** a colleague has challenged at least one number and you have either changed it or written down why you didn't.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A misspelled requirement is silently ignored | Rename a field in a copy of the brief and run it | `extra="forbid"` rejects unknown fields |
| The average hides a group of users you always fail | Delete the "Weakest question type" check and narrow the question mix | A separate check on the worst group |
| Nothing passes, so the tool picks the least bad option | Set `max_p95_seconds` to 6 | `chosen` is empty and the report names the miss |
| The estimate is treated as a benchmark | Double a success rate and watch the decision follow | Assumptions sit in one labelled file, and the ADR asks for a pilot |
| The question set doesn't match real traffic | Remove all `multi_step` questions | Nothing here can. Sample real questions before you trust the result |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-01` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Give success rates a low and a high value. Report whether the decision holds across the whole range.
- Add a monthly cost for each component, so that running an index is no longer free.
- Export the decision report as JSON and write a second program that reads it using only the published schema.
- Find the monthly volume at which hosting your own model would beat the managed one.

## Optional integrations

None needed. Task 3 can use any model you already have. A local model costs nothing and keeps your text on your machine. A hosted model charges per token and receives whatever you send, so use invented questions.

## References

- [The C4 model](https://c4model.com/) for the four diagram levels
- [Architectural Decision Records](https://adr.github.io/) for templates and examples
- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) on choosing the simplest pattern
- [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) and [strict extra fields](https://docs.pydantic.dev/latest/api/config/)
- AIMLJourney: [AI architecture patterns](https://aimljourney.com/read/w01-ai-architecture-patterns) and [non-functional requirements for AI](https://aimljourney.com/read/w01-non-functional-requirements-for-ai)
