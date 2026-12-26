# Package a skill and offer it over MCP and A2A

**Week 13: Agent skills and protocol interoperability**

## The problem

A company has written down how it checks expenses, files receipts, books travel and explains payslips. Pasting all of it into every prompt costs money and confuses the assistant. So each topic becomes a skill: a folder that the assistant opens only when it needs it. Now everything depends on one sentence, the description, because that is all the assistant sees at first.

At the same time, two other systems want to use the expense rule. One calls tools, the other talks to agents. If each gets its own copy, the copies will soon disagree.

## What you will learn

- Write a skill folder: a name, a description, instructions, references and a script.
- Measure how often a description leads to the wrong skill, or to none.
- Compare the cost of loading everything with loading on demand.
- Offer one rule as an MCP tool and as an A2A agent, and see how each handles a missing value.
- Check protocol messages against a table of required fields.

## Architecture

```mermaid
flowchart LR
  Q[Request] --> D{Which description<br/>fits?}
  D -- none --> N[Answer without a skill]
  D -- two fit equally --> A[Ask the person]
  D -- one --> B[Open SKILL.md] --> F[Open a reference<br/>only if needed]
  B --> S[check.mjs:<br/>the expense rule]
  M[MCP client in n8n] -- tools/call --> S
  G[A2A client in n8n] -- SendMessage --> S
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A skill folder | One long system prompt | There are two or three short topics and every request needs them |
| An MCP tool | An A2A agent | The other side must ask questions, take its time, or keep a task open |
| A script for the rule | Instructions in words | The task needs judgement and there is no exact rule |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Agent Skills](https://agentskills.io/specification) | Format as published in December 2026 | Open format | The four skill folders |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License (source available, free for internal use) | Sends the MCP and A2A messages |
| [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28) | 2026-07-28 | Open specification | The rule as a tool |
| [Agent2Agent protocol](https://a2a-protocol.org/latest/specification/) | 1.0 | Open specification | The rule as an agent |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Comparing answers and checking messages |

## Set up

You need Docker with Compose v2 and about 1 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-13-package             # shows what would be downloaded
sh low-code/lab.sh setup week-13-package --download
```

## Run it

```sh
sh low-code/lab.sh check week-13-package
```

- 22 of 24 requests lead to the right decision. `expected/misses.csv` shows the two that don't: "Do I get my dinner money back?" and "Where do old receipts go?"
- Loading all files would cost about 969 tokens for every request. Loading on demand costs 248 on average, of which 161 are the four names and descriptions. These counts are estimates.
- Six complete expenses get the same answer in three ways. For the two without a value for "receipt", the MCP tool returns an error, and the A2A agent asks and keeps the task open.

| File | What it is |
| --- | --- |
| `skills/*/SKILL.md` | The skills. Start with the descriptions. |
| `skills/expense-check/scripts/check.mjs` | The one rule that everything calls |
| `fixtures/requests.csv` | 24 requests with the right decision |
| `fixtures/shapes.csv` | Fields that each message must have |
| `workflow/call-both.json` | The MCP and A2A calls, as a picture |

Open the workflow with `sh low-code/lab.sh open week-13-package`, go to <http://localhost:5678> and create the local owner account with a made-up email. To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`.

## Experiments

Use `sh low-code/lab.sh run week-13-package` after each change.

### 1. Repair a description

Extend the description of `expense-check` so that "Do I get my dinner money back?" finds it.

**Done when:** `out/misses.csv` has one line left, no other request changed, and you know from `out/tokens.csv` what your longer description costs for every request, including those that never need it.

### 2. Lower the bar

Set `words_that_must_match` to 1 in `settings.json`.

**Done when:** you can explain why "Where do old receipts go?" now leads to a question instead of a skill, and whether you prefer that to silence.

### 3. Change the policy once

A meal may now cost 45. Change it in one place.

**Done when:** `out/answers.csv` shows expense E3 as allowed in all three columns, and you can say which file you would have forgotten if MCP and A2A each had a copy.

### 4. Break a message

In `workflow/call-both.json`, change `ROLE_USER` to `user` in the first A2A message, as older versions of the protocol wrote it. Then undo that and set the header `A2A-Version` to 0.3.

**Done when:** you can explain why the first mistake is noticed only by the shape check, why the second one stops every answer, and which of the two is easier to find in production.

## Failure modes

```sh
sh low-code/lab.sh break week-13-package description-says-too-little
sh low-code/lab.sh break week-13-package description-claims-everything
sh low-code/lab.sh break week-13-package copied-rule-gets-old
sh low-code/lab.sh break week-13-package agent-forgets-the-task
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `description-says-too-little` | "Helps with money things" is never chosen | The 24 labelled requests |
| `description-claims-everything` | One skill takes requests from the other three | The same requests |
| `copied-rule-gets-old` | The A2A agent uses last year's meal limit | The three answers differ |
| `agent-forgets-the-task` | The answer to the agent's question finds no open task | The second message fails |

## Verify your work

- `sh low-code/lab.sh check week-13-package` ends with "all checks passed".
- Give your four descriptions to someone who doesn't know the skills, and let them sort ten requests.
- You can point at the field that connects the second A2A message with the first.

## What is real and what is simulated

**Real:** the skill folders and their format check, the shared script, and the MCP and A2A messages sent over HTTP to a small supplied server.

**Simulated:** the choice of skill. A model reads meaning, and this program only counts shared words, so the 22 of 24 says nothing about a model. What carries over is the method: labelled requests, including some that need no skill. Whether a request needs a reference file is given in the table. Token counts are one per four characters.

The server covers the few operations used here. The shape check looks for required fields. That is not a conformance test, and no other vendor's client was tried. There is no sign-in, which a real server needs.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All data is made up.

```sh
sh low-code/lab.sh stop week-13-package-a-skill
```

This removes the containers and the scratch files. Downloaded images stay.

## References

- [Agent Skills: the format](https://agentskills.io/specification)
- [MCP: tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
- [A2A: specification](https://a2a-protocol.org/latest/specification/)
