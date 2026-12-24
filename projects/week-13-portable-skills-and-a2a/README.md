# Week 13: Package a skill once and share it across agents

**Level:** intermediate · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Pinecroft Goods sells kitchenware. Its data team knows how to check a stock file before importing it: which problems matter, in what order, and what not to "fix". That knowledge sits in one agent's enormous prompt. The warehouse's agent doesn't have it, and imported a file last week in which every kettle cost the wrong amount.

Copying the prompt into every agent makes them all slower and more expensive, and the copies drift apart. You'll package the know-how as a skill, then offer the same check in two other ways: as a tool to call and as a remote agent to talk to. You'll also test the part people forget, which is whether the agent picks the skill when it should.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Agent skills | Write a portable `SKILL.md` with a script and a reference file | `skills/` |
| Progressive disclosure | Load labels, instructions and resources one layer at a time | `skills.py` |
| Skill selection | Measure missed and needless picks | `selection.py` |
| A2A | Discover an agent, answer its question, follow a task | `a2a.py`, `client.py` |
| MCP next to A2A | Say which one fits, with a written decision | `docs/` |
| Failure taxonomy | Name what went wrong first in a run | `taxonomy.py` |

Start with [the CSV skill](skills/csv-health-check/SKILL.md), then read `skills.py`, `selection.py`, `a2a.py`, `client.py` and `taxonomy.py`.

## Architecture

```mermaid
flowchart LR
  request[User request] --> select[selection.py<br>compare with labels]
  select -->|picked| body[SKILL.md body]
  body -->|when needed| ref[references/]
  body -->|when needed| script[scripts/<br>separate process]
  tool[MCP-style tools/call] --> script
  agent[A2A agent<br>task with states] --> script
  other[Another team's agent] --> tool
  other --> agent
```

A **skill** is a folder with a `SKILL.md`. Its first lines hold a name and a description, and those are all the agent sees at first. **Progressive disclosure** means the rest is opened only when a request calls for it.

**A2A** (Agent2Agent) lets agents from different teams exchange messages about a **task**, which has an id and a state. This project follows the message shapes of A2A 1.0 for `SendMessage`, `GetTask`, `CancelTask` and the agent card. It leaves out streaming, push notifications, sign-in and saved tasks. The MCP side handles only `tools/call`. The week 12 project builds the rest of such a server.

## Design decisions and trade-offs

**Labels first.** For one CSV request the demo loads 569 estimated tokens instead of 1,891 for every file. The price is an extra decision: if the label doesn't match the user's words, the skill stays shut. With two tiny skills you could load everything. The gap grows with every skill you add.

**Scripts for exact work.** Counting duplicate keys is a job for code. The script's source never enters the context, only its short report does. Writing notes that a customer can follow is a job for the model, so that stays in the instructions.

**Resolve paths, then check.** `safe_path` follows `..` and symlinks before asking whether the result is inside the skill. Searching the string for `..` would miss a symlink. This protects file reads. It doesn't stop a script from doing something harmful, so read a skill before installing it, as you would any program.

**Three ways to share, one script.** The [decision record](docs/adr-tool-skill-or-agent.md) explains when to use each. In short: a skill when our agent does the work, a tool when the caller has every input, an agent when the other side may need time or have a question.

**A word-counting selector.** It stands in for a model. A real model understands more wording, so your scores will differ. The test method stays the same.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-13-portable-skills-and-a2a
```

## Run it

```bash
uv run python -m w13_skills_a2a demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The selection part starts like this:

```text
Skill selection: 13 of 20 right
  changelog-notes   precision 75%           recall 50%
  csv-health-check  precision 80%           recall 67%
```

**Precision** asks: when the skill opened, was it needed? **Recall** asks: when it was needed, did it open? The wrong picks explain the numbers. "What shipped since Tuesday?" shares no words with the label, so nothing opens. "Which git commit introduced this bug?" shares two, so the release notes skill opens for a debugging question.

The next part shows one check through both protocols:

```text
The same check as an MCP-style tool
  tools/call -> error: missing argument: key
  tools/call -> result
and as an A2A agent, over HTTP requests handled in this process
  agent card -> Data review desk, A2A 1.0
  SendMessage -> TASK_STATE_INPUT_REQUIRED: Which column should be unique?
```

The tool fails and forgets. The agent holds the file, asks, and continues the same task when the answer arrives.

Now try the skills and change the conditions:

```bash
uv run python -m w13_skills_a2a run changelog-notes 1.5.0
uv run python -m w13_skills_a2a run csv-health-check sku
uv run python -m w13_skills_a2a select --vague
uv run python -m w13_skills_a2a select --threshold 3
uv run python -m w13_skills_a2a exchange --key colour
```

Add `--file` to `run` to use your own commits or CSV. With `--threshold 3` the selector gets 14 of 20 right and never opens a skill needlessly, but each skill now misses half of its own requests. Which is better depends on what a miss costs you.

## Your tasks

### 1. Write better labels

Before you change anything, add ten new requests to `requests.json` in your own words and set them aside as a check. Then edit the two descriptions to fix wrong picks among the original twenty. Keep each under 400 characters.

**Done when:** the original set reaches at least 16 of 20, and you've reported the score on your ten held-back requests, even if it's worse.

### 2. Predict the effect of poor labels

Look at `VAGUE` in `selection.py`. Predict precision and recall for thresholds 1 and 2, then run `select --vague` with both.

**Done when:** you can explain why precision reaches 100% at threshold 2 while recall collapses, using one request as the example.

### 3. Add a third skill

Package something you explain to colleagues often. Give it instructions, a script or a reference file, and a "Done when" list. Add at least four requests that need it and two that look similar but don't.

**Done when:** it loads, its script has a smoke test, and you've recorded whether adding it changed the scores of the other two skills.

### 4. Give tasks a deadline

A task that waits for an answer waits forever. Inject a clock into `ReviewAgent`, and fail tasks that have waited longer than a limit, with a message that says why.

**Done when:** a test moves the clock, sees `TASK_STATE_FAILED`, and shows that a late answer is refused with code -32004.

### 5. Teach the rules about J10

The rules and the person disagree on run J10. The agent checked the file against the `name` column without asking which one is the key. Read the run, then decide whether to add a rule, a new label, or nothing.

**Done when:** you've written down your choice and its reason, and the other eleven runs keep their labels.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The right skill never opens | "What shipped since Tuesday?" | The selection test. Nothing at run time |
| A skill opens for the wrong job | "Add a missing CSV column with the tax rate" | Precision in the same test |
| A path escapes the skill folder | Ask `safe_path` for `../changelog-notes/SKILL.md` | The path is resolved before the check |
| A reply is lost and the message is sent again | Send the same `messageId` twice | The agent returns the existing task |
| The remote agent's question is ignored | Run J07 in `trajectories.json` | The taxonomy names it. Your client must treat it as unfinished |
| Anyone can read any task | Call `GetTask` with a guessed id | Nothing here. A real server checks who owns the task |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-13-portable` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Keep tasks in SQLite so they survive a restart. Decide what happens to a task that was working when the process died.
- Sign the skill folder with a hash per file, and refuse to run a script that changed after review.
- Compare a run with and without the skill body, using a model you have, on five real files.
- Classify your own agent's runs. Ask a second person to label them too, and measure how often you agree.

## Optional integrations

**A coding agent that supports Agent Skills.** The folders in `skills/` follow the open format, so you can copy one into such an agent's skills folder. I haven't tested them in a particular product here. The agent's provider receives your prompt, the skill text and the script output, and charges as usual. Use the sample files first.

## References

- [Agent Skills specification](https://agentskills.io/specification) for the folder and frontmatter rules
- [A2A protocol specification 1.0.1](https://a2a-protocol.org/v1.0.1/specification/) for tasks, messages and error codes
- [MCP tools, revision 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) for `tools/call`
- [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/), the commit style the first skill reads
- AIMLJourney: [agent skills](https://aimljourney.com/read/w13-agent-skills) and [the A2A protocol](https://aimljourney.com/read/w13-a2a-protocol)
