# Prove a threat model with attacks that run

**Week 33: Threat modeling and trusted control plane**

## The problem

A company lets agents close tickets and read invoices for its staff. The security review has a spreadsheet of threats, and every row says "mitigated". Nobody has tried any of the attacks. An auditor asks for proof.

A good result is a list in which "proven" means that an attack ran and was refused, and in which an untested control is easy to see.

## What you will learn

- Describe threats by the boundary they cross, and rank them.
- Swap a person's login for a pass with a few rights, one destination and a short life.
- Attack those rules one at a time.
- Tell "we have a control" apart from "we saw it work".
- Check that refusals are written down too.

## Architecture

```mermaid
flowchart LR
  P[Person's rights] --> O[Pass office:<br/>fewer rights, one<br/>service, short life]
  A[Agent] -- asks --> O
  O -- signed pass --> A
  A -- pass --> T{Tool service checks:<br/>signature, service, age,<br/>first use, right, tenant}
  T --> L[(Audit log)]
  X[Threat list] --> R[SQL: proven,<br/>broken, not tested]
  L & T --> R
```

Each arrow that enters the pass office or the tool service crosses a trust boundary. The n8n flow plays the agent, both when it behaves and when it attacks.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A pass for each call | Give the agent the person's own login | Never. One leaked login opens everything the person can do. |
| Passes used once | Passes that work until they expire | Many calls a second to the same service, where asking each time costs too much. Keep the life very short. |
| Three states: proven, broken, not tested | A tick box for "mitigated" | Never for a high risk. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The flow that asks for passes and attacks |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Joining threats to attack results |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied pass office and tool services |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-33             # shows what would be downloaded
sh low-code/lab.sh setup week-33 --download  # downloads it, at most 430 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-33
```

Four normal calls work and eight attacks are refused. `expected/attacks.csv` gives the reason for each refusal. Then read `expected/coverage.csv`:

| State | Threats |
| --- | --- |
| proven | T01 to T07, all with a risk of 6 or more |
| not tested | T08 (a changed library) and T09 (too many calls) |

Risk is likelihood times impact, each from 1 to 3. Two threats are honestly open. They are below the limit for this release, and the report says so.

Then open the flow and follow the data through it:

```sh
sh low-code/lab.sh open week-33
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, and open **Week 33: attack every threat**. Choose **Execute workflow**, then click **Pass, maybe edited** and decode the part of a pass before the dot with any Base64 tool to see what it contains.

To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`. Then run `sh low-code/lab.sh run week-33`.

| File | What it is |
| --- | --- |
| `fixtures/threats.csv` | The threat model: boundary, risk and control |
| `fixtures/calls.csv` | Four normal calls and eight attacks |
| `settings.json` | People, rights and the controls you can switch off |
| `workflow/attack-the-threat-model.json` | The n8n workflow, ready to import |
| `stub/server.mjs` | Supplied pass office and tool services |
| `sql/report.sql` | Coverage and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-33-prove-the-threat-model/`, then use `sh low-code/lab.sh run week-33` to see the new results. `git checkout low-code/week-33-prove-the-threat-model` puts the originals back.

### 1. Switch off two controls

In `settings.json`, set `signature` and `audit_refusals` to `false`. Before you run the lab, write down which threats will become `broken`.

**Done when:** you can explain why T07 is broken although every attack on it is still refused, and which attack now succeeds.

### 2. Find the control behind the control

Set `longest_life_seconds` to 86400. A05 is still refused and A06 is not.

**Done when:** you can say what each of the two attacks tests, and why one of them alone would have given false confidence.

### 3. Raise a risk

A supplier was attacked last month. In `fixtures/threats.csv`, raise the likelihood of T08 from 1 to 2.

**Done when:** the release is blocked, and you have written the attack you would need: what you would change in the library, and which control should notice it.

### 4. Write your own attack

Add a line to `fixtures/calls.csv` in which `ben` asks for `tickets.write` to close his own ticket K-7. Predict the status and the reason.

**Done when:** your attack appears in `out/attacks.csv` with the reason you predicted, and you can name the step that removed the right: the pass office or the tool service.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-33 audience-ignored
sh low-code/lab.sh break week-33 pass-works-twice
sh low-code/lab.sh break week-33 threat-without-a-test
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `audience-ignored` | The billing service accepts a pass made for the ticket service | Attack A03 succeeds, so T03 is broken |
| `pass-works-twice` | A copied pass still works after its first use | Attack A04 succeeds |
| `threat-without-a-test` | Someone removes the attack for T06. No attack succeeds, and everything looks fine. | T06 is high risk and has no attack that ran |

## Verify your work

- `sh low-code/lab.sh check week-33` ends with "all checks passed".
- You can point to the trust boundary each threat crosses.
- You can explain the difference between a refused attack and a missing one.
- Your list of open threats has a reason and an owner for each.

## What is real and what is simulated

**Real:** the signed passes, the swap, every check in the tool service, the HTTP calls, the attacks and the audit log.

**Simulated:** the people and tickets. Time is simulated too: the caller tells the server how many seconds have passed, which a real server must never accept. The swap follows the idea of OAuth token exchange but not its message format, and the service doesn't check who asks for a pass. The signing key and the list of used passes disappear when the server stops.

An attack that was refused proves one attack, not the absence of others.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-33
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [RFC 8693: OAuth 2.0 Token Exchange](https://www.rfc-editor.org/rfc/rfc8693)
- [RFC 9700: security practice for OAuth 2.0](https://www.rfc-editor.org/rfc/rfc9700)
- [OWASP Threat Modeling Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Threat_Modeling_Cheat_Sheet.html)
- [Microsoft: the STRIDE threat categories](https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-threats)
- [MCP: security best practices](https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices)
