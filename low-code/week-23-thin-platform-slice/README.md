# Build one thin slice of an AI platform

**Week 23: Integrated enterprise platform build**

## The problem

A company wants an "AI platform". The plan has twelve services and a year of work. After three months there are six services, and still nobody can ask a question and get an answer.

A good result is one narrow path that works from end to end: a question goes in, access is checked, documents are searched, a model answers, and every step is recorded. It is small, but its borders are in the right places, so parts can be replaced later.

## What you will learn

- Build one working path before building wide.
- Keep modules apart inside one process, and split them only when there is a reason.
- Use the API contract as the test, and compare it with the released version.
- Swap a model provider without callers noticing.
- Let a release check read evidence and say no.

## Architecture

```mermaid
flowchart TD
  C[Caller] -- OpenAPI contract --> API
  subgraph one[One process, clear borders]
    API --> P[Policy module]
    P --> R[Retrieval module]
    R --> M[Model port]
    API & P & R & M -.-> A[(Audit)]
  end
  P <--> OPA[OPA]
  M -- adapter alpha --> X[Provider A]
  M -- adapter beta --> Y[Provider B]
  T[Contract test] --> C
  A & T --> G{Release check}
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| One process with modules | A service for each module | Teams release at different speeds, or one part needs to scale alone. |
| Policy before search | Filter the results afterwards | Never for private documents. A later filter has already read them. |
| Adapter chosen by a setting | Provider library used everywhere | A prototype you will throw away. |
| No answer from the policy means no access | Allow when the policy is down | Public content only. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied platform and contract test |
| [Open Policy Agent](https://www.openpolicyagent.org/docs) | 1.23.3 | Apache-2.0 | The access policy, written in Rego |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | Two model providers with different formats |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The release check |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-23             # shows what would be downloaded
sh low-code/lab.sh setup week-23 --download  # downloads it, at most 250 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-23
```

The lab sends ten requests, swaps the model provider by a setting, restarts the platform and sends the same ten again. Start with `expected/answers.csv`:

- **C01 and C05** ask the same question for two companies and get different documents.
- **C03 and C04** ask about salaries. HR gets the document. An employee is told that nothing was found in the documents they may read.
- **C07 and C08** are refused before any search.

`expected/trails.csv` shows the chain for each request, such as `ana > assistant-api > retrieval > model:alpha`. `expected/contract_changes.csv` compares the new contract with the released one: one optional field was added, which breaks nobody. `expected/release.csv` holds the decision.

| File | What it is |
| --- | --- |
| `contract/openapi.json` | The new contract, version 1.1.0 |
| `contract/openapi-released.json` | The contract callers use today |
| `policy/` | Access policy and users |
| `documents.json` | Five documents for two companies |
| `stub/server.mjs` | Supplied platform slice |
| `platform-test.mjs` | Supplied contract test |
| `mock/mock.json` | Two providers, opens in the Mockoon desktop app |
| `sql/report.sql` | The release check and the checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-23-thin-platform-slice/`, then use `sh low-code/lab.sh run week-23` to see the new results. `git checkout low-code/week-23-thin-platform-slice` puts the originals back.

### 1. Let visitors in, one step at a time

In `policy/access.rego`, add `"visitor"` to the roles that are allowed, and run the lab. Then also add `"visitor": ["normal"]` to `levels`.

**Done when:** you can explain why the visitor `temp` is still refused after the first step, and why the lab fails after the second one until you change the expected status in `fixtures/cases.csv`.

### 2. Break a caller on paper

In `contract/openapi.json`, add a property `language` of type `string` to `Question`, and add it to `required`.

**Done when:** the release check stops although every reply is still correct. Then change the contract so that the new field is allowed without breaking anyone.

### 3. Lose the policy service

In `steps.txt`, change `kill stub` to `kill stub opa`.

**Done when:** all beta requests that reach the policy get a 403, and you can say who would call you first if this happened in production. Decide what the status should be, so that callers can tell "not allowed" from "policy is down".

### 4. Lose the provider

Change the same line to `kill stub mock`.

**Done when:** you can find the 502 replies and their audit trails, and you have sketched where a fallback to the other adapter belongs without touching the retrieval or policy modules.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-23 contract-renames-a-field
sh low-code/lab.sh break week-23 adapter-lets-the-provider-format-through
sh low-code/lab.sh break week-23 search-ignores-the-level
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `contract-renames-a-field` | The new contract calls `citations` now `sources`. | The contract test and the comparison with the released contract. |
| `adapter-lets-the-provider-format-through` | The beta adapter returns the provider's object instead of its text. | The contract test. The status is still 200. |
| `search-ignores-the-level` | Retrieval filters by company but not by level. | An employee who receives the salary document. The contract and the audit trail look perfect. |

## Verify your work

- `sh low-code/lab.sh check week-23` ends with "all checks passed".
- You can follow one request ID through all steps in `out/audit.jsonl`.
- You can name the file you would edit to add a third provider, and the files you would not touch.
- You can say what evidence the release check reads, and one thing it does not look at.

## What is real and what is simulated

**Real:** the platform process, the policy calls, the adapter swap, the contract tests, the audit trail and the release check.

**Simulated:** the two model providers, which repeat the source text, and the login. The header `x-demo-user` is only a name, and anyone could send any name.

Retrieval counts shared words in five documents. The contract test covers the parts of JSON Schema that this contract uses, not all of it. The audit file is append only by convention. A real one needs storage that the application can't change.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-23
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: a typed client

This route was not run when the project was tested. [OpenAPI Generator](https://openapi-generator.tech/docs/generators) can create client libraries from `contract/openapi.json` in many languages. Generate one from each version of the contract and compare them, which shows a caller's view of a change.

## References

- [OpenAPI Specification 3.1](https://spec.openapis.org/oas/v3.1.0)
- [OPA: policy language](https://www.openpolicyagent.org/docs/policy-language)
- [Martin Fowler: Monolith first](https://martinfowler.com/bliki/MonolithFirst.html)
- [Alistair Cockburn: Hexagonal architecture](https://alistair.cockburn.us/hexagonal-architecture)
