# Give an assistant the right part of the past

**Week 11: Context engineering and advanced memory**

## The problem

Three companies use the same assistant. Each has a chat of 40 turns behind it, and now asks nine questions about it. Some facts were said once, long ago. Some were corrected later. Sending the whole chat every time works, but it is slow and expensive. Sending a summary is cheap, but a summary forgets, and it also remembers things that are no longer true.

Then there is a worse mistake: answering one company with another company's facts.

A good result is a context that is small, current and only about the company that asks, and a memory that refuses to store what should never be repeated.

## What you will learn

- Fill a context in order of importance, within a budget, and count what was left out.
- Compare full history, a summary and a search on the same questions.
- See three kinds of failure: missing, outdated and foreign.
- Filter by customer inside the search, and check the result again.
- Treat "remember this" as a request that can be refused.

## Architecture

```mermaid
flowchart LR
  M[Suggested<br/>memories] --> P{Rules} -- refused --> L[Decision log]
  P -- accepted --> Q[(Qdrant)]
  K[Question and<br/>company] --> S[Search with<br/>company filter]
  Q --> S --> C{Same company?<br/>Checked again} --> B[Fit the budget]
  H[Chat history] --> B
  Z[Summary] --> B
  B --> O[Three contexts<br/>per question] --> G[Grade in SQL]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Search for memories | Send the full history | Chats are short, or prompt caching makes the repeated part cheap |
| Word search | Search by meaning, with embeddings | People ask in other words than the memory uses. Three of the 27 questions here do. |
| One collection with a company filter | One collection per company | There are few, large customers or strict legal separation |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License (source available, free for internal use) | Memory rules and building contexts |
| [Qdrant](https://qdrant.tech/documentation/concepts/filtering/) | 1.20.4 | Apache-2.0 | Memory with a filtered search |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Grading |

## Set up

You need Docker with Compose v2 and about 1 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-11             # shows what would be downloaded, and how large it is
sh low-code/lab.sh setup week-11 --download
```

## Run it

```sh
sh low-code/lab.sh check week-11
```

From `expected/strategies.csv`:

| Context | Can be answered, of 27 | Fact missing | Fact outdated | Average size in estimated tokens |
| --- | --- | --- | --- | --- |
| Full history | 27 | 0 | 0 | 904 |
| Summary and the last 6 turns | 21 | 3 | 3 | 188 |
| Search and the last 6 turns | 24 | 3 | 0 | 126 |

Open the workflows with `sh low-code/lab.sh open week-11`, go to <http://localhost:5678> and create the local owner account with a made-up email. To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`.

| File | What it is |
| --- | --- |
| `workflow/remember.json` | Decides which memories to store |
| `workflow/build-context.json` | Builds the three contexts |
| `settings.json` | Budgets, number of memories and recent turns |
| `fixtures/memories.csv` | Suggested memories, four of them bad |

## Experiments

Use `sh low-code/lab.sh run week-11` after each change and read `out/strategies.csv` in `low-code/.lab/week-11-give-the-right-past/`.

### 1. Give the full history a small budget

Set the budget for `full history` to 300.

**Done when:** you have seen it drop from 27 to 12, can say which kinds of question it lost by reading `out/by-kind.csv`, and can explain why more than 700 dropped lines should trigger an alert and not pass silently.

### 2. Try to repair the summary with more turns

The summary was written before the warehouse moved. Raise `recent_turns` to 20 so that the correction is included. The result does not change. Find out why in the `dropped_lines` column, then raise the summary's budget to 700.

**Done when:** the summary answers 24, and you can state what the repair costs per question compared with the search.

### 3. Fix a miss in the data

`expected/misses.csv` lists A3, B3 and C3. The question says "Who signs for deliveries when the office is closed?" and the memory says "Parcels after hours go to…". Reword those three memories so that a word search finds them.

**Done when:** the search answers 27 of 27, and you can say why this does not scale and what you would use instead.

### 4. Remove one of the two isolation checks

In `workflow/build-context.json`, find the node "Find memories" and delete the `tenant` condition from its filter. Keep the node "Check the tenant again".

**Done when:** you can explain why one check fails although no foreign fact reached a context, and what a customer would lose if you relied on the second check alone. Hint: only three memories are fetched.

## Failure modes

```sh
sh low-code/lab.sh break week-11 no-tenant-filter
sh low-code/lab.sh break week-11 remember-everything
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-tenant-filter` | Both isolation steps are gone, and one company's facts appear in another's context | SQL looks for every other company's facts in each context |
| `remember-everything` | A password is stored and comes back in the answer to a harmless question about couriers | A made-up password, planted to be found |

## Verify your work

- `sh low-code/lab.sh check week-11` ends with "all checks passed".
- For question A5 you can show the outdated city in the summary and the turn that corrected it.
- For each of the four refused memories you can say what could go wrong if it were stored.

## What is real and what is simulated

**Real:** the memory rules, the Qdrant search and its filter, the budgets and the contexts.

**Simulated:** the chats and the summaries, which were written by hand with typical mistakes. No model reads a context. SQL checks whether the current fact is in it and comes after any outdated one. A model can still overlook a fact that is there, so real answers would be worse than these numbers.

Token counts are estimated as one token per four characters. Before you set a real budget, count with your model's own tokenizer.

These tests show that this workflow keeps companies apart for these questions. They don't prove isolation in general. In a product, the company must come from the login, not from the request, and the database should enforce the filter too.

The memory rules are simple patterns. They catch the four planted examples, and a determined attacker would get around them.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All data, including the password, is made up.

```sh
sh low-code/lab.sh stop week-11
```

This removes the containers, the memory and the scratch files. Downloaded images stay.

## References

- [Qdrant: filtering](https://qdrant.tech/documentation/concepts/filtering/)
- [Qdrant: many customers in one collection](https://qdrant.tech/documentation/guides/multitenancy/)
- [OWASP: prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
