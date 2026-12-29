# See where the tokens, seconds and money go

**Week 2: LLM internals and token economics**

## The problem

A team put a chat assistant into their app. The dashboard says replies start in 5 milliseconds. Users say they stare at an empty box. The bill grows faster than the traffic, and on busy mornings everything stalls.

A good result is a measurement that agrees with what users feel, a server that stops working for people who have left, and a price for each kind of request.

## What you will learn

- Measure the first useful token, not the first byte.
- Cancel a stalled stream and make sure the server notices.
- Limit how much work may wait, and say no early.
- Compute how temperature and top-p change which word comes next.
- See why the same text can cost a different number of tokens.
- Price new, cached and output tokens separately.

## Architecture

```mermaid
flowchart LR
  P[Probe:<br/>normal, leaves, stalls,<br/>slow reader, burst of 8] -->|asks| Q{Room in<br/>the queue?}
  Q -- no --> X[429 at once]
  Q -- yes --> S[2 slots stream<br/>tokens]
  S -->|start line, then tokens| P
  P --> T[Timings]
  S --> C[Server's own counts]
  T & C --> R[SQL report]
  V[Vocabulary, word scores,<br/>prices] --> R
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Turn users away when 3 are waiting | Let everyone wait | Batch jobs that nobody is watching. |
| Give up after 400 ms of silence | A limit on total time | Short replies of a known length. |
| Newline-separated JSON | Server-sent events | Browsers, which reconnect to event streams by themselves. The Python project for week 34 covers this. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22 | MIT | The supplied pretend server and probe |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Tokens, sampling, costs and checks |

## Set up

You need Docker with Compose v2 and 1 GB of free disk. From the repository root:

```sh
sh low-code/lab.sh setup week-02-stream-tokens-and-costs             # shows what would be downloaded
sh low-code/lab.sh setup week-02-stream-tokens-and-costs --download  # downloads it, about 115 MB
```

## Run it

```sh
sh low-code/lab.sh check week-02-stream-tokens-and-costs
```

Then open the results in `low-code/.lab/week-02-stream-tokens-and-costs/out/`:

- `speed_on_this_computer.csv` has your real timings. When this lab was tested, a normal reply sent its first byte after 5 ms and its first token after 158 ms. A dashboard that watches bytes shows the wrong number.
- `outcomes.csv` counts how each case ended. Of the burst of eight, five finished and three were turned away.
- `server_streams.csv` is the server's side: how many tokens it made for each request, and how many after the user had gone.

The arithmetic is in `expected/`:

| File | What to look for |
| --- | --- |
| `tokens.csv` | Adding an order number takes the plain sentence from 4 tokens to 7. German needs 17 for a text of similar length, because this vocabulary knows little German. |
| `sampling.csv` | At temperature 0.2, "refund" has a 98% chance. At 1.5 it has 46%. |
| `costs.csv` | Ten pages sent again cost $28.20 per 1,000 requests. Read from the cache, they cost $4.22. |

You control everything from `settings.json` and the tables in `fixtures/`. The programs `probe.mjs` and `stub/server.mjs` are there to read, not to change.

## Experiments

Change a file, then use `sh low-code/lab.sh run week-02-stream-tokens-and-costs`.

### 1. Buy two more slots

Set `slots` to 4 in `settings.json`. Before you run it, predict how many of the eight burst users finish and how long the slowest waits for a first token.

**Done when:** you have compared your prediction with `outcomes.csv` and `slowest_first_token_ms`, and can explain why check 4 now fails although the service got better.

### 2. Give up too early

Set `first_token_ms` to 450 and leave `give_up_after_silence_ms` at 400. See what happens to the normal requests.

**Done when:** you can explain how a timeout meant to catch broken streams ended healthy ones, and you have written a rule for choosing it. Should the wait before the first token have its own limit?

### 3. Find the temperature that says banana

In `sql/tokens.sql`, change the list of temperatures until "banana" reaches a 5% chance.

**Done when:** you have the temperature, a little above 2.5, and can say whether top-p at 90% would still keep "banana" out, and why.

### 4. Find what really drives the bill

Request B costs less than request C. In `fixtures/requests.csv`, raise B's output tokens until they cost the same.

**Done when:** you have the number, about 1,860 output tokens, and can say which you would shorten first in your own system: long inputs or long answers.

## Failure modes

```sh
sh low-code/lab.sh break week-02-stream-tokens-and-costs
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `cancel-ignored` | The server keeps writing after the user leaves. The stalled stream also keeps its slot, so the burst turns away four users instead of three. | The server's own count of tokens after the user left. |
| `unbounded-queue` | Nobody is turned away. All eight finish, but the last ones wait far longer for a first token. | The burst check. Compare `slowest_first_token_ms` with the normal run. |
| `slow-reader-ignored` | The server keeps producing for a reader who can't keep up, and holds the rest in memory. | The largest amount the server had buffered. |

## Verify your work

- `sh low-code/lab.sh check week-02-stream-tokens-and-costs` ends with "all checks passed".
- You can say which number a dashboard should show, and what it would have shown before.
- You have one sentence on why no partial answer may be stored as complete.

## What is real and what is simulated

**Real:** the HTTP streaming, both timings, the queue, the slots, the cancellation, the buffering, and all the arithmetic.

**Simulated:** the model. Tokens are the word "word", produced at the speed in `settings.json`. The vocabulary has about 60 pieces, where a real one has many thousands, so only the pattern carries over: rare words, numbers and less common languages need more tokens. Prices are invented. The KV cache columns in `costs.csv` count tokens the model must process. They are a formula, not a measurement, and don't translate directly into seconds.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access.

```sh
sh low-code/lab.sh stop week-02-stream-tokens-and-costs
```

### Optional: a real local model

This route was not run when the project was tested. With [Ollama](https://docs.ollama.com/api/introduction) installed and a small model downloaded, stream a prompt:

```sh
curl -N http://localhost:11434/api/generate -d '{"model": "YOUR_MODEL", "prompt": "Explain a refund policy in two sentences."}'
```

The last line reports `prompt_eval_count`, `eval_count` and their durations. Run each prompt at least five times and compare the spread. A faster second run hints that a prefix was reused, but doesn't prove it.

## References

- [Ollama: usage metrics](https://docs.ollama.com/api/usage)
- [Node.js: backpressure in streams](https://nodejs.org/en/learn/modules/backpressuring-in-streams)
- [MDN: AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController)
- [Hugging Face: tokenizer summary](https://huggingface.co/docs/transformers/tokenizer_summary)
- [The Curious Case of Neural Text Degeneration, which introduced top-p](https://arxiv.org/abs/1904.09751)
