# Week 33: Attack your own agent platform until the threat model is true

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented company lets support agents, the software kind, read orders and make refunds. The first version gave the agent one API key. It worked for every customer, every tool and every amount, and it never expired.

The security review produced a twelve-page threat model. It says "tokens are validated" and "least privilege is applied". Six months later nobody knows if either sentence is true. The code has changed and the document hasn't.

You'll build the platform again with a control plane: a small trusted part that decides what an agent may do and hands out a short pass for exactly that. The threat model becomes data, and every serious threat in it names an attack that runs with the tests.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Threat modeling | Describe flows, boundaries and threats so a program can find gaps | `threats.py`, `threats.json` |
| Tokens and keys | Verify without trusting the token's own claims about itself | `tokens.py` |
| Token exchange | Turn broad rights into a narrow pass that records who acted | `exchange.py` |
| Tool server | Refuse passes meant for others, and never forward one | `services.py` |
| Secure SDK | Make the safe way the shortest way | `sdk.py` |
| SBOM policy | Turn a parts list into a decision | `sbom.py` |
| Attacks | Test a defence by trying to get past it | `attacks.py` |

Start with `fixtures/threats.json`, then read the files in that order.

## Architecture

```mermaid
flowchart LR
  user[Ana, a person] --> agent
  subgraph runtime[agent runtime, not trusted]
    agent[Agent and SDK]
  end
  subgraph core[trusted core]
    control[control plane<br>decide, exchange, log]
  end
  agent -->|session, own identity, exact request| control
  control -->|pass: 60 s, one audience, one request| agent
  agent -->|pass| tools[support-tools<br>MCP-style server]
  tools -->|swap the pass| control
  tools -->|new pass| payments[payments]
```

Every pass says who it is for (`sub`), which agents acted (`act`), where it is valid (`aud`), what it allows (`scope`), when it ends (`exp`) and which request it covers (`bind`).

## Design decisions and trade-offs

**The agent isn't trusted, even though we wrote it.** It reads emails, and an email can contain instructions. So nothing safe depends on the agent's judgement. The amount limit is checked in the control plane, where text can't reach it.

**Rights can only shrink.** A pass holds what the person has, limited by what this agent may use at this service. A powerful user doesn't make a report agent powerful.

**A pass covers one exact request.** It contains a fingerprint of the tool and its arguments. Raising the amount afterwards breaks it. The cost is a visit to the control plane for each call. For harmless reads at high volume, a pass per session is a fair compromise.

**Swap, never forward.** If the tool server passed the caller's token on to payments, payments would have to accept tokens issued for somebody else. Then any service that sees a token could use it anywhere. The MCP specification forbids this too.

**Two different kinds of "only once".** The single-use pass stops an attacker who captured it. The idempotency key stops an honest client that retried. You need both, because a retry gets a new pass.

**HMAC for signing.** It needs only the standard library. Its weakness is serious: every service that can check a pass can also forge one. Real platforms sign with a private key and publish the public one. Rotation works the same way.

**No switch to turn protection off.** The tests remove defences from the outside. An `insecure=True` option would end up in production.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-33-trusted-control-plane
```

## Run it

```bash
uv run python -m w33_control_plane demo
```

The signatures, checks and HTTP applications are real and run in one process. The companies, packages and orders are invented, and the "agent" is a few lines of code. The full output is in [expected/demo.txt](expected/demo.txt). Part 1 shows what payments received:

```text
  payments saw a pass for ana at acme, scope refunds:write, through support-tools <- helper-agent
```

Read it from right to left: the helper agent asked the tool server, which asked payments, all on behalf of Ana. That line answers "who made this refund?" a year later.

Part 4 runs the attacks:

```text
  T01   9 high A forged pass claims to be signed with no algorithm                401 invalid_token
  T06   9 high A read-only user's agent asks for refund rights                    invalid_scope
  T08   9 high An agent asks for another tenant's order by number                 404 not_found
```

All 15 high-risk threats are stopped. I wrote both sides, so on its own that proves little. The more useful test is `test_each_attack_works_once_its_defence_is_removed`. It takes away one defence at a time and expects the attack to succeed, for all 18 attacks. A threat nobody thought of isn't in the list at all.

Explore from here:

```bash
uv run python -m w33_control_plane threats
uv run python -m w33_control_plane threats --id T09
uv run python -m w33_control_plane refund --cents 4001
uv run python -m w33_control_plane sbom --package fastapi
```

The refund of 4,001 cents gets a pass and is still refused, because the order cost 4,000. The control plane knows the rules for agents. The service knows its orders. Neither can do the other's job.

## Your tasks

### 1. Find a hole

One order for 4,000 cents can be refunded twice with 4,000 cents, using two valid passes. Confirm it in a test first. Then add a threat with its attack, and fix it in the service that knows about refunds.

**Done when:** `threats` lists your new threat as stopped, and removing your fix makes the attack work again.

### 2. Rate your own system

Copy `threats.json` and describe something you work on: at least four components, two boundaries and eight threats. Give each a likelihood and an impact.

**Done when:** `gaps` returns only entries you can explain, and a colleague has disagreed with at least one of your numbers.

### 3. Close the endless loop

T18 is accepted, not solved. Limit how many passes an agent gets per minute, using the injected clock.

**Done when:** T18 names an attack that is stopped, a second agent is unaffected while the first is limited, and `accepted_by` is gone.

### 4. Let a person approve

Refunds above the limit are refused. Add an approval: a named person confirms one exact request, and the control plane then issues the pass. The agent must not be able to approve for itself.

**Done when:** an approved 50,000-cent request for ORD-1 gets a pass, the same approval fails for any other amount, and the log names the approver.

### 5. Measure the price of a short life

Change `PASS_SECONDS` to 5, 60 and 900. For each, count the exchanges needed for 100 identical reads spread over ten minutes when the agent reuses its pass, and how long a stolen read pass stays useful.

**Done when:** you have a table with both numbers, and a sentence that defends your choice.

### 6. Check a real parts list

Run `sbom` for a package you depend on. Look up two of the entries marked `unknown` and find their licence in the project itself.

**Done when:** you know why the tool said "unknown", and have written down what your team would do about a licence it doesn't recognise.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The token chooses how it is checked | T01 | One fixed algorithm |
| An agent is taken over and noticed | T12 | No new passes. One already issued lives up to 60 seconds |
| A signing key leaks | T15 | `revoke`, which also ends valid sessions signed with it |
| The replay list lives in one process | Run two copies of the service and send one pass to each | Nothing here. Share the list, for example in a database |
| Verifiers can forge passes | Call `keys.sign` from a service | Nothing here. Use asymmetric keys |
| Many small refunds stay under the limit | Send ten of 9,999 cents | Nothing here. Add a total per person and day |
| The model describes last year's system | Add a flow to `threats.json` without a threat | `gaps` reports it, if somebody adds the flow |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-33` also runs every command above and compares the demo with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Bind each pass to a key held by the agent, so a stolen pass alone is worthless. DPoP, RFC 9449, describes one way.
- Move the control plane behind HTTPS and decide what services do when it can't be reached.
- Chain the log entries with hashes so a deleted line can be noticed.
- Generate the diagram from `threats.json`, so the picture can't disagree with the data.

## Optional integrations

**Keycloak** is an open source identity server that can replace the login and token parts. It is free to run on your own machine, and invented users never leave it. Check its documentation for which kinds of token exchange your version supports.

What this project leaves out: real login, consent screens, client registration, encryption, and most of MCP. Only the shape of `tools/call`, the 401 answer and the metadata address are here. Don't use this token code in production. Use a maintained library.

## References

- [OAuth 2.0 Token Exchange, RFC 8693](https://www.rfc-editor.org/rfc/rfc8693.html)
- [OAuth 2.0 Protected Resource Metadata, RFC 9728](https://www.rfc-editor.org/rfc/rfc9728.html)
- [MCP authorization specification](https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization)
- [OWASP threat modeling cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Threat_Modeling_Cheat_Sheet.html)
- [CycloneDX specification](https://cyclonedx.org/specification/overview/)
- AIMLJourney: [threat modeling](https://aimljourney.com/read/w33-threat-modeling) and [OAuth scopes and token audience](https://aimljourney.com/read/w33-oauth-scopes-and-token-audience)
