# Build a knowledge base that forgets on request

**Week 7: Enterprise knowledge controls**

## The problem

Two companies, North and South, use the same assistant. It searches a copy of their documents. On Monday someone deletes a form and takes a page away from the staff. On Tuesday the assistant still quotes both. On Wednesday the deletion finally arrives, and on Thursday a stuck queue delivers an old message that brings the form back.

A good result is an assistant that never quotes the other company, holds back what has changed, keeps deleted things deleted, and says nothing at all when it can't check the rules.

## What you will learn

- Take the company and the groups from the session, never from the request.
- Filter inside the search, then check every hit again against the source.
- Send changes through an outbox so that none gets lost.
- Use versions and tombstones so that old messages do no harm.
- Keep a log that helps you and gives nothing away.

## Architecture

```mermaid
flowchart LR
  P[(PostgreSQL:<br/>source of truth)] -->|outbox| D[n8n: deliver]
  D -->|only if newer| Q[(Qdrant:<br/>search copy)]
  U[Request with<br/>a session] --> G[n8n: gateway]
  G -->|1. may they search?| O[OPA policy]
  G -->|2. search with filter| Q
  G -->|3. check each hit| O
  P -->|who may read<br/>what right now| G
  G --> A[Answer]
  G --> L[Log without content]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| One collection with a tenant filter | One collection for each company | A few large customers, or a contract that demands separation. |
| Second check against the source | Trust the index | Never for access rights. For harmless public pages it saves a step. |
| Outbox in the same transaction | Write to both systems from the application | You can accept that the two sometimes disagree. |
| Tombstone | Delete the point | You can prove that no old message can arrive late. |

The policy only protects requests that go through the gateway. Qdrant itself answers everyone who can reach its port. `out/index.csv` shows this: the third flow reads both companies without any session. So the network must allow only the gateway to reach the database, and the database needs its own key. This lab publishes no database port on your computer, but inside its private network every container can reach Qdrant.

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | Delivery and gateway |
| [Open Policy Agent](https://www.openpolicyagent.org/docs) | 1.23.3 | Apache-2.0 | Both access decisions |
| [Qdrant](https://qdrant.tech/documentation/) | 1.20.4 | Apache-2.0 | Vector search |
| [PostgreSQL](https://www.postgresql.org/docs/17/) | 17 | PostgreSQL License | Documents, versions, outbox |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Report and checks |

## Set up

You need Docker with Compose v2, 2 GB of free disk and 3 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-07             # shows what would be downloaded
sh low-code/lab.sh setup week-07 --download  # downloads it, about 650 MB in all
```

## Run it

```sh
sh low-code/lab.sh check week-07
```

This takes about 45 seconds. Seven requests are asked in four rounds. Follow Ana, who works for North, in `expected/rounds.csv`. `n1v2` means passage n1, version 2.

| Round | What happened before | Ana sees | Held back |
| --- | --- | --- | --- |
| 1 | The index was filled | n1v1 n6v1 n7v1 n3v1 | |
| 2 | n1 changed, n3 was revoked, n6 was deleted. The index doesn't know yet. | n7v1 | n1 n6 n3 |
| 3 | The changes arrived | n1v2 n8v1 n7v1 | |
| 4 | The policy service was killed | nothing | |

Between rounds 3 and 4, the first eleven changes arrive a second time. `expected/index_after_replay.csv` shows that n6 is still a tombstone without text.

To see the flows, use `sh low-code/lab.sh open week-07` and go to <http://localhost:5678>. `open` runs only the steps before the first flow. Use `run` to execute the whole lab and the editor to read and change the flows.

| File | What it is |
| --- | --- |
| `workflow/` | Three n8n flows: deliver, ask, look behind the gateway |
| `policy/kb.rego` | Two decisions, in about 30 lines |
| `policy/data.json` | Who belongs to which company and group |
| `db/` | Documents, triggers, outbox and the changes |
| `fixtures/requests.csv` | The seven requests |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-07`. Results are in `low-code/.lab/week-07-knowledge-base-that-forgets/out/`.

### 1. Give one person one more group

In `policy/data.json`, add the group `finance` to Lea. Before you run the lab, write down every line of `rounds.csv` that will change.

**Done when:** your list was right: s3 appears in r3 and r4 in the first three rounds, nothing changes for North, and all checks still pass.

### 2. Choose between old and nothing

In `policy/kb.rego`, delete the line `now.version == hit.version` from decision 2. The gateway may now show a passage that was changed but not yet updated.

**Done when:** you can explain round 2. Ana gets the old payment rule n1v1, and n3 and n6 are still held back. Then decide for a real case, such as prices or medicine, whether an old answer is better than none. One check fails, because it stands for the strict choice.

### 3. Take the filter out of the search

In `workflow/2-ask.json`, open the node **Search with the filter**. Remove `filter: $json.decision.filter,` and set `limit` to 3.

**Done when:** you have seen that nobody sees a forbidden passage, yet Lea now gets one passage instead of two, and the log names passages of the other company. Put the filter back and keep the limit of 3 to compare. Which of the two protections would you give up last?

### 4. Find the text that is still there

Passage n6 was deleted. Search for the word "fax" in `out/waiting.csv`. The outbox still holds the old text. Extend `db/confirm.sql` so that it also deletes confirmed outbox lines of deleted documents.

**Done when:** "fax" is gone from `waiting.csv` and all checks pass. Then list three more places where a real system would still have the text, and how long each keeps it.

## Failure modes

```sh
sh low-code/lab.sh break week-07
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `tenant-from-the-request` | Lea writes "north" in her request and reads the other company's passages | Every answer is checked for its company |
| `second-check-missing` | Revoked and deleted passages are shown until the index catches up | Round 2, before the delivery |
| `version-guard-missing` | Old messages overwrite new ones, and the deleted form is back | The index is compared with the source |
| `text-in-the-log` | Questions and passages end up in a log that more people can read | The log is searched for every known text |

## Verify your work

- `sh low-code/lab.sh check week-07` ends with "all checks passed".
- You can say which protection still works if the index is behind, if the policy service is down, and if someone reaches the database port.
- You have a list of every place that holds a copy of a document.

## What is real and what is simulated

**Real:** the policy decisions, the database triggers and transactions, the filtered search, the version guard inside Qdrant, the late messages, and the killed policy service.

**Simulated:** the companies, people and documents. A session is a name in a file. A real gateway must verify a signed token from your identity provider. The vectors are four hand-written numbers.

**What the checks can't show:** check 6 compares the other company's passages, counts and scores before and after a change, and finds no difference. That is limited evidence. It doesn't measure response times, and a search method with shared statistics, such as BM25 across all tenants, could still reveal something.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access. All data is made up.

```sh
sh low-code/lab.sh stop week-07
```

## References

- [Qdrant: multitenancy](https://qdrant.tech/documentation/guides/multiple-partitions/)
- [Qdrant: points and conditional updates](https://qdrant.tech/documentation/concepts/points/)
- [Qdrant: security](https://qdrant.tech/documentation/guides/security/)
- [Open Policy Agent: policy language](https://www.openpolicyagent.org/docs/policy-language)
- [Transactional outbox pattern](https://microservices.io/patterns/data/transactional-outbox.html)
