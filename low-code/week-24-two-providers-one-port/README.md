# Put two model providers behind one port

**Week 24: Platform hardening and cloud AI portability**

## The problem

"We can switch providers at any time, we have an adapter." Then the switch happens. Prompts that asked for JSON come back with a friendly sentence in front. A retry loop hammers a request that can never succeed. The cost report compares token counts that don't mean the same thing.

A good result is a port that is honest: it says what is the same with both providers, what is weaker with one of them, and what doesn't work at all.

## What you will learn

- Write down what each provider can do, and use that table in the code.
- Tell exact, lossy and impossible translations apart.
- Turn many error codes into a few kinds with one retry decision each.
- Know which numbers must not be compared between providers.

## Architecture

```mermaid
flowchart LR
  C[11 cases] --> P{Port: can this<br/>provider do it?}
  P -- no --> R[Refuse before<br/>calling]
  P -- weaker --> N[Add a note] --> A
  P -- yes --> A[Adapter alpha or beta]
  A <--> M[Mock provider]
  A --> O[One shape: text, tools,<br/>finish, tokens, error, retry]
  R & O --> T[Matrix: same,<br/>lossy or refused]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A mapping file with capabilities | Find out by trying | Never in production. A dropped feature often gives a normal-looking answer. |
| Lossy features leave a note | Refuse them as well | The caller depends on the feature, such as JSON that a program reads. |
| Three kinds of error | Pass on the provider's code | Debugging. Log the original code too. |
| A small common shape | Support every feature of both | You use one provider and need its special features. Then a port is only extra work. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied port and adapters |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | Two providers with different formats |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The matrix and the checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-24-two             # shows what would be downloaded
sh low-code/lab.sh setup week-24-two --download  # downloads it, at most 220 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-24-two
```

Each case goes to both providers. From `expected/matrix.csv`:

| case id | needs | how | same | tokens alpha | tokens beta |
| --- | --- | --- | --- | --- | --- |
| P01 | - | exact on both | true | 12 | 15 |
| P02 | system instruction | exact on both | true | 27 | 34 |
| P03 | tool call | exact on both | true | 46 | 63 |
| P04 | JSON by schema | one is lossy | false | 33 | 51 |
| P05 | seed | one is lossy | false | 13 | 18 |
| P06 | image input | one refuses | false | 0 | 316 |
| P07 | - | exact on both | true | 109 | 111 |
| P08 | - | exact on both | true | 10 | 12 |
| P09 | - | exact on both | true | 0 | 0 |
| P10 | - | exact on both | true | 0 | 0 |
| P11 | - | exact on both | true | 0 | 0 |

- **P03.** One provider sends the arguments of a tool call as text, the other as an object. After the adapter, both are the number 17.
- **P04.** The second provider has no setting for a schema, so the adapter asks for JSON in the prompt. The reply starts with "Here you are:", and a program that expects JSON would fail.
- **P06.** The first provider can't read images. The port refuses and makes no call.
- **P09 to P11.** Six different error codes become three kinds, each with the same retry decision for both.

Look at the token columns. The text is the same in P01 to P03, and the counts are not.

| File | What it is |
| --- | --- |
| `mapping.json` | Capabilities, finish reasons and error codes |
| `cases.json` | Eleven cases and what each one needs |
| `port.mjs` | Supplied port with two adapters |
| `mock/mock.json` | Both providers, opens in the Mockoon desktop app |
| `sql/report.sql` | Matrix and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-24-two-providers-one-port/`, then use `sh low-code/lab.sh run week-24-two` to see the new results. `git checkout low-code/week-24-two-providers-one-port` puts the originals back.

### 1. Meet an unknown error

In `mapping.json`, rename `overloaded` to `other`, as if the provider had introduced a new code.

**Done when:** you can see what the port does with a code it doesn't know, and you have decided whether "do not retry" is the right default for your callers.

### 2. Let the table lie

Change the capability `image input` of `alpha` from `refuse` to `exact`. Run the lab and read the request for P06 in `out/sent.jsonl`.

**Done when:** you can show that the picture was dropped and only the question was sent. Explain why a real provider might have answered that question anyway.

### 3. Get lucky once

In `mock/mock.json`, remove "Here you are: " from the reply for P04.

**Done when:** both providers now return the same text, but the note is still there. Say why one good reply doesn't change the entry in the capability table, and what evidence would.

### 4. Add a new way to stop

In `mock/mock.json`, change the stop reason `refusal` to `safety_stop`. Watch two checks fail, then repair the mapping.

**Done when:** all checks pass again after a change in `mapping.json` only, with no change to the port.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-24-two loses-things-silently
sh low-code/lab.sh break week-24-two overload-is-treated-as-final
sh low-code/lab.sh break week-24-two tool-arguments-stay-text
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `loses-things-silently` | The port no longer leaves notes about weaker features. | The two lossy cases without a note. |
| `overload-is-treated-as-final` | One provider's overload error is marked as "do not retry". | The comparison of retry decisions. |
| `tool-arguments-stay-text` | The first adapter forgets to parse the arguments of a tool call. | The comparison of exact features, where 17 is text on one side and a number on the other. |

## Verify your work

- `sh low-code/lab.sh check week-24-two` ends with "all checks passed".
- You can say for each feature whether a switch is safe, weaker or impossible.
- You can explain why `same = true` for these cases doesn't mean that two models are equally good.
- You know which entry you would test first with a real provider.

## What is real and what is simulated

**Real:** the adapters, the capability check, the error mapping and the comparison.

**Simulated:** both providers. Their formats borrow ideas from real APIs, but `alpha` and `beta` are made up, and all replies and token counts were written by hand.

A port makes formats the same, not behaviour. Two models can give different answers to the same request, so a switch needs its own quality test, such as the release gate in the other week 24 project. Streaming, caching and prices are left out.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-24-two
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: compare with real formats

This route is reading only and was not run when the project was tested. Compare `mapping.json` with the documentation of two real services, for example the [Amazon Bedrock Converse API](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html) and [function calling in Gemini on Google Cloud](https://docs.cloud.google.com/gemini/platform/models/tools/function-calling). Write your own capability table with a link for every entry. Calling these services needs an account, costs money and sends your text to a third party.

## References

- [Amazon Bedrock: Converse API](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html)
- [Google Cloud: function calling](https://docs.cloud.google.com/gemini/platform/models/tools/function-calling)
- [Mockoon: response rules](https://mockoon.com/docs/latest/route-responses/dynamic-rules/)
