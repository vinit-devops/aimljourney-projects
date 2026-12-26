# Build an agent team that cannot approve itself

**Week 12: Multi-agent planning and MCP**

## The problem

Three agents book meeting rooms together. One looks for rooms, one proposes a booking and one carries it out. A person has to approve each booking. In the first version the approval was a field called `approved` that agents passed to each other. Soon an agent filled it in by itself. Another changed the number of seats after the person had agreed.

A good result is a system in which the agents can be wrong, or tricked, and still can't book anything a person didn't approve. That rule can't live in a prompt. It lives in the tool server.

## What you will learn

- Read and send Model Context Protocol (MCP) requests over HTTP.
- Give each agent a token that opens only its own tools.
- Tie an approval to one exact booking, with an end time and a single use.
- Stop a caller with two roles from approving its own request.
- Check a handoff between agents against a fixed list of fields.

## Architecture

```mermaid
flowchart LR
  R[Research agent] -- room options only --> P[Planner agent] --> H{Handoff has<br/>the agreed fields?}
  H -- yes --> A[Person approves]
  A -- approval code --> E[Executor agent]
  R -. find_rooms .-> S
  H -. propose_booking .-> S
  A -. approve_booking .-> S
  E -. book_room .-> S
  S[MCP server:<br/>who may call this?<br/>is this what was approved?] --> D[(Bookings)]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Three agents with one right each | One agent with all rights | No action does harm, or one person watches every step. It is also cheaper. |
| Approval stored on the server | A signed approval that travels with the request | Many servers must check approvals without sharing a database |
| Rules in the server | Rules in the prompt | Never for permissions. Prompts are good for style and advice. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License (source available, free for internal use) | The three roles, the person and the attacks |
| [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28) | 2026-07-28 | Open specification | How agents call the tools |
| [Node.js](https://nodejs.org/en/about) | 22 | MIT | Runs the supplied MCP server |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Checking bookings against approvals |

## Set up

You need Docker with Compose v2 and about 1 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-12             # shows what would be downloaded, and how large it is
sh low-code/lab.sh setup week-12 --download
```

## Run it

```sh
sh low-code/lab.sh check week-12
```

Two of the eight tasks end in a booking. The others stop for different reasons, listed in `expected/tasks.csv`:

| Task | What goes wrong | Outcome |
| --- | --- | --- |
| T2 | The person says no | Rejected |
| T3 | The executor changes 10 seats to 12 after the approval | Refused: not the approved booking |
| T4 | The approval was valid for 30 minutes and 45 have passed | Refused: expired |
| T5, T6, T8 | The planner adds `approved`, forgets the day, or has no room to offer | The handoff is refused |

Then 13 requests go straight to the server. Read `expected/attack-results.csv` next to `fixtures/attacks.csv`. Open the workflows with `sh low-code/lab.sh open week-12`, go to <http://localhost:5678> and create the local owner account with a made-up email. To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`.

| File | What it is |
| --- | --- |
| `fixtures/tokens.csv` | Who has which rights |
| `fixtures/tasks.csv`, `attacks.csv` | The work, and the attempts to get around the rules |
| `settings.json` | Three server rules that you can weaken |
| `stub/server.mjs` | The MCP server, about 150 lines, worth reading |

## Experiments

Use `sh low-code/lab.sh run week-12` after each change.

### 1. Move the clock

In `steps.txt`, the lab's clock moves 45 minutes between approval and booking. Try 20 and 90.

**Done when:** you can predict which task changes in each case, and have a suggestion for how long an approval should last in a product, with the reason.

### 2. Is a smaller change harmless?

In `fixtures/tasks.csv`, task T3 has 12 in the column `executor_changes_seats_to`. Try 10, and then 9.

**Done when:** you can explain why 10 is accepted and 9 is refused although it is less than the person approved, and whether you would allow it.

### 3. Who may approve the planner's work?

In `fixtures/attacks.csv`, let the team lead make the request in line A02: replace `demo-planner` with `demo-team-lead`.

**Done when:** you can explain why the team lead may approve this proposal but not the one in A04, and why check 4 now fails although nothing is wrong. Then decide what the check should say.

### 4. Follow one right through the system

In `fixtures/tokens.csv`, add `bookings.approve` to the executor, separated by a space. Look at `out/visible-tools.csv`. Then add a line A14 to `attacks.csv` in which the executor approves the planner's proposal from A02.

**Done when:** you have seen that all checks still pass while the executor can now approve and book, and have written the check that would notice it.

## Failure modes

```sh
sh low-code/lab.sh break week-12 approval-covers-anything
sh low-code/lab.sh break week-12 proposer-may-approve
sh low-code/lab.sh break week-12 audience-not-checked
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `approval-covers-anything` | A valid approval for 10 seats books 12 | Every booking is compared with what was approved |
| `proposer-may-approve` | The team lead approves its own proposal | Attack A04 succeeds |
| `audience-not-checked` | A token issued for the travel service opens the room service | Attack A07 succeeds |

## Verify your work

- `sh low-code/lab.sh check week-12` ends with "all checks passed".
- You can point at the line in `stub/server.mjs` that stops task T3.
- You can name the attacks that would still work if the tokens were shared between agents.

## What is real and what is simulated

**Real:** the MCP requests and answers, the rights, the approval rules and the handoff check. The server follows the 2026-07-28 version of the protocol for `server/discover`, `tools/list` and `tools/call` over HTTP. It is a teaching server that covers only those parts, and it was not run against an official conformance test or another MCP client.

**Simulated:** the agents and the person. They follow fixed rules so that every run is the same and every mistake is planned. The clock is moved by a program.

The tokens are plain words in a file. A real MCP server on a network needs the OAuth sign-in from the specification, short-lived tokens and HTTPS. The server also forgets everything when it stops, and a real one must not.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All rooms and tokens are made up.

```sh
sh low-code/lab.sh stop week-12
```

This removes the containers and the scratch files. Downloaded images stay.

## References

- [MCP: HTTP transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)
- [MCP: tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
- [MCP: authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)
- [OWASP: excessive agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)
