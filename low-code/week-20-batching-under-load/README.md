# Find out why a model server slows down

**Week 20: Inference architecture, serving and optimization**

## The problem

A chat assistant feels fast in the morning and slow at noon. Average speed looks fine. One engineer wants a bigger GPU, another wants "continuous batching", a third says it is memory. Each of them could be right.

A good result separates three questions: how long until the first word appears, how steadily the rest arrives, and what each answer that someone waited for costs.

## What you will learn

- Tell time to first token (TTFT) apart from time per later token (TPOT).
- Explain why a batch that waits for its slowest member hurts everyone behind it.
- Spot memory pressure from restarts and wasted tokens.
- See what reading long prompts in chunks improves, and what it costs.
- Price useful answers instead of tokens.

## Architecture

```mermaid
flowchart LR
  A[Requests] --> Q[Waiting line]
  Q -- slot and memory free --> B[Running batch<br/>up to 8]
  B -- each step: one token each,<br/>plus prompt tokens --> B
  B -- no free memory block --> X[Newest one restarts] --> Q
  B --> D[Finished] --> R[SQL: TTFT, TPOT,<br/>pauses, cost]
```

The simulator moves in steps, like a real serving engine. The time of one step is:

```text
step_base_ms + ms_per_running_request x running + ms_per_prompt_token x prompt tokens read
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Continuous batching | Static batching | Overnight jobs where all answers have the same length and nobody waits. |
| Restart the newest request when memory runs out | Copy its memory to the CPU | Long prompts that are expensive to read again. |
| Read long prompts in chunks | Read each prompt in one go | Prompts are short, or only the first token matters. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied simulator |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Percentiles, cost and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-20-b             # shows what would be downloaded
sh low-code/lab.sh setup week-20-b --download  # downloads it, at most 120 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-20-b
```

The lab runs 80 requests through seven scenarios. These are the results in `expected/summary.csv`:

| scenario | p50 ttft ms | p95 ttft ms | mean tpot ms | worst pause ms | restarts | wasted tokens | in time | usd per 1000 useful |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| calm-static | 90 | 115 | 21.0 | 21 | 0 | 0 | 80 | 2.773 |
| calm-continuous | 90 | 115 | 21.0 | 21 | 0 | 0 | 80 | 2.773 |
| busy-static | 12575 | 23341 | 26.0 | 28 | 0 | 0 | 45 | 0.719 |
| busy-continuous | 1732 | 3614 | 35.0 | 164 | 0 | 0 | 80 | 0.215 |
| tight-memory | 5575 | 10849 | 38.8 | 292 | 35 | 5939 | 77 | 0.292 |
| long-prompts | 5275 | 9808 | 44.9 | 1078 | 0 | 0 | 77 | 0.288 |
| long-prompts-chunked | 5465 | 10225 | 44.6 | 130 | 0 | 0 | 75 | 0.301 |

Three things to notice:

- **Calm.** With a request every four seconds, both kinds of batching give the same numbers. A better scheduler can't help a server that has nothing to schedule. It is also the most expensive scenario for each answer, because the GPU is mostly idle.
- **Busy.** Static batching makes most people wait for a long answer they didn't ask for. Its price per useful answer is higher, because many users gave up.
- **Chunked prompts.** The longest pause shrinks a lot. The first token arrives slightly later, and the cost goes up a little.

| File | What it is |
| --- | --- |
| `scenarios.csv` | One line for each load and memory setup |
| `settings.json` | Step times, batch size, patience and hourly price |
| `simulator.mjs` | Supplied simulator |
| `sql/report.sql` | Percentiles, cost and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-20-batching-under-load/`, then use `sh low-code/lab.sh run week-20-b` to see the new results. `git checkout low-code/week-20-batching-under-load` puts the originals back.

### 1. Find the memory cliff

Add three lines to `scenarios.csv` that copy `tight-memory` with 36, 30 and 21 blocks. Run the lab and plot or list the restarts, wasted tokens and p95 TTFT against the number of blocks.

**Done when:** you can name the smallest number of blocks with no restarts (36 still has one), and describe how p95 TTFT grows below it.

### 2. Pick a chunk size

Copy `long-prompts-chunked` with chunk sizes of 64, 512 and 1024 tokens. Compare the longest pause with the p95 TTFT.

**Done when:** you have a table of four chunk sizes and a choice for a voice assistant and for a summary tool, with a reason for each.

### 3. Change the load, not the server

At what arrival gap does `busy-static` stop losing users? Try gaps between 220 and 900 ms and watch `in_time`.

**Done when:** you can give the gap at which all 80 requests finish in time (between 400 and 500 ms), and show that continuous batching still serves everyone at 120 ms.

### 4. Question the price

Raise `give_up_after_ms` to 60000 in `settings.json`. The server did the same work, but the price of static batching drops.

**Done when:** you can explain why the price changed, and argue which patience value your own product should use.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-20-b continuous-waits-like-static
sh low-code/lab.sh break week-20-b chunk-size-ignored
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `continuous-waits-like-static` | New requests are admitted only when the batch is empty. | The p95 time to first token under load. The chunking check fails too, because nobody is streaming while a prompt is read. |
| `chunk-size-ignored` | The chunk setting is read but never used. | The longest pause between tokens, which no average would show. |

## Verify your work

- `sh low-code/lab.sh check week-20-b` ends with "all checks passed".
- You can say which scenario has a queue problem, which has a memory problem and which has a prompt problem, using one number for each.
- You can explain why the average TPOT hides the pause caused by a long prompt.
- You can say what must be measured on a real server before you buy anything.

## What is real and what is simulated

**Real:** the scheduling logic, the block counting, the restarts, and the percentiles and costs worked out from them.

**Simulated:** the server. There is no model and no GPU. The step times, memory size and hourly price are invented settings, so use the results to understand causes, not to predict your own latency.

The step equation is a straight line, and real hardware isn't that simple. Engines such as vLLM also share memory between requests with the same beginning, which this simulator leaves out.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-20-b
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: measure a real server

This route was not run when the project was tested. If you have a machine with a supported GPU, run [vLLM](https://docs.vllm.ai/en/latest/) with a small model and its own benchmark client, then compare the shape of the curves with this lab. A rented GPU charges by the hour, including the time spent loading the model.

## References

- [Orca: iteration-level scheduling, OSDI 2022](https://www.usenix.org/conference/osdi22/presentation/yu)
- [Efficient memory management for large language model serving with PagedAttention](https://arxiv.org/abs/2309.06180)
- [vLLM documentation](https://docs.vllm.ai/en/latest/)
