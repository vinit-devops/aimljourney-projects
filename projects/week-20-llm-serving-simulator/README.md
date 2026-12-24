# Week 20: See why a model server slows down under load

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A support team hosts its own language model on one GPU. In testing, answers start almost at once. On Monday morning forty-eight people use it together, the first word takes nine seconds, and nobody can say what ran out: compute, memory or patience.

Somebody suggests a second GPU. Somebody else wants to go back to a hosted API. Before spending money, the team needs to know which resource is the limit, how many people one GPU can serve well, and what a useful answer costs.

You'll build that understanding with a simulator small enough to read in one sitting. Then you'll use a real benchmark client, so that you can replace the invented numbers with measured ones.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Continuous batching | Explain why re-planning at every step beats fixed groups | `engine.py` |
| KV cache memory | Follow blocks from allocation to preemption | `blocks.py` |
| Chunked prefill | Trade first-token wait against pauses in running answers | `engine.py` |
| Serving metrics | Compute TTFT, TPOT, p95 and cost per good answer | `metrics.py` |
| Benchmarking | Measure a streaming server from many clients at once | `loopback.py` |
| Provider selection | Apply hard requirements before comparing prices | `providers.py` |

Four terms first. **TTFT** is time to first token, the wait before anything appears. **TPOT** is time per output token after that. **Prefill** is the work of reading the prompt, and **decode** is producing the answer one token at a time. The **KV cache** is GPU memory that holds what the model has already worked out for each token, so it isn't recomputed at every step.

Read the files in this order: `workload.py`, `blocks.py`, `engine.py`, `metrics.py`, `loopback.py`, `providers.py`.

## Architecture

```mermaid
flowchart LR
  work[workload.py<br>request sizes and arrivals] --> engine[engine.py<br>static or continuous scheduler]
  profile[profile.json<br>invented GPU speeds] --> engine
  blocks[blocks.py<br>paged KV cache] <--> engine
  engine --> metrics[metrics.py<br>TTFT, TPOT, p95, cost]
  stub[loopback.py<br>stub server] --> client[loopback.py<br>async client, real clock]
  client --> metrics
  metrics --> providers[providers.py<br>rule out, then price]
```

The simulator and the real client produce the same thing: a list of token timestamps per request. One metrics module reads both.

At each step the continuous scheduler does four things:

1. Give every running answer room for one more token. If no block is free, evict the newest request, which will recompute its cache later.
2. Admit waiting requests while their prompts fit.
3. Spend the step's token budget on decodes first, then on pieces of prompts.
4. Advance the clock by a fixed cost, plus a cost per prompt token, plus a cost per decoding request.

## Design decisions and trade-offs

**Simulate steps, not kernels.** Three numbers describe the GPU. That is enough to show queueing, stalls and memory pressure, and far too little to predict your hardware. A profiler on a real card answers a different question.

**Evict the newest request.** The oldest always moves forward, so the system can't deadlock. The cost is wasted work, because an evicted prompt is read again. Copying its cache to main memory is the alternative, and it pays off when recomputing is slower than the transfer.

**Refuse what can never fit.** A request larger than the whole cache would be admitted and evicted forever. It is rejected on arrival and counted as a failure.

**Divide the bill by good answers.** A GPU costs the same when everyone gives up waiting. Cost per token hides that. Here only answers within both latency targets count.

**Closed loop by default.** Each simulated client waits for its answer before asking again, like a fixed group of users. That kind of test slows down along with the server and can hide a queue. Use `--rate` for an open loop, where requests arrive whether or not the server is ready. It suits public traffic better.

**Static batching gets a fair chance, but not a clever one.** It reserves the worst case for each request and pads prompts, as a simple batch job would. It does stream tokens as they appear. For overnight work with no waiting user, it can be perfectly adequate.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-20-llm-serving-simulator
```

## Run it

```bash
uv run python -m w20_serving_sim demo
```

Every number in this output is simulated. The full text is in [expected/demo.txt](expected/demo.txt). The first table:

```text
                         TTFT p50 TTFT p95 TPOT p95  gap p95  tok/s      good  $/1k good
 4 clients  static          2.46s    6.32s     14ms     14ms    135    94/240       2.24
 4 clients  continuous      0.07s    0.57s     19ms    115ms    245   240/240       0.49
16 clients  static         17.60s   26.07s     14ms     14ms    135     4/240      52.55
16 clients  continuous      0.10s    0.81s     36ms    117ms    531   239/240       0.22
48 clients  static         57.54s   70.24s     14ms     14ms    135     4/240      52.55
48 clients  continuous      6.09s    9.00s     61ms    429ms    571     2/240      24.94
```

Look at the last row. Going from 16 to 48 clients raises throughput by 8%, from 531 to 571 tokens per second, and nearly every answer misses its targets. A dashboard that shows only tokens per second would call that an improvement. Continuous batching didn't fail here. The memory filled up, and the third section of the output confirms it: with four times the blocks, TTFT p95 drops from 9.0 to 3.4 seconds.

Static batching has a better TPOT in every row. Few answers run together, so each one is quick once it starts. The waiting happens before that.

Now find the limit yourself, change the arrival pattern, and price the options:

```bash
uv run python -m w20_serving_sim load --clients 8,16,24,32
uv run python -m w20_serving_sim load --rate 4 --chunk 256 --blocks 2400
uv run python -m w20_serving_sim choose --volumes 100000,1000000 --data-must-stay
```

The next two commands use a real clock. They start a stub server on a loopback port and measure it. The stub sleeps between words, so the numbers describe the stub and your laptop, not a model. They change from run to run, which is part of the lesson.

```bash
uv run python -m w20_serving_sim bench --clients 1,8,32
uv run python -m w20_serving_sim bench --clients 64 --server-limit 16
```

## Your tasks

### 1. Find the last safe load

Write down how many clients you think one GPU can serve with at least 95% good answers. Then search with `load --clients`.

**Done when:** you can name the highest passing number to within two clients, and say whether TTFT or TPOT broke first.

### 2. Tune the chunk size

Section 2 of the demo shows a pause of 726 ms with whole prompts and 28 ms with 64-token chunks, but the small chunks push TTFT p95 to 2.59 seconds. Predict the best chunk for an open loop at 3 requests per second, then try at least five values on three seeds.

**Done when:** you have a table with TTFT p95 and gap p95 per chunk, and a choice that still holds on all three seeds.

### 3. Share a common system prompt

Many requests start with the same instructions. Add a reference count to each block in `blocks.py`, so that full blocks of an identical prefix are stored once. A block goes back to the free list when its last user leaves.

**Done when:** a new test shows two requests with a shared 320-token prefix using 20 fewer blocks than before, and the existing test for lost blocks still passes after you adapt it to counts.

### 4. Change who gets evicted

Evict the request with the most free-able blocks instead of the newest. Predict what happens to the number of preemptions and to TTFT p95 with 600 blocks and 48 clients. Check that no request can be evicted forever.

**Done when:** `test_every_request_finishes_or_is_refused` passes with your policy, and you can say who pays for the improvement, if there is one.

### 5. Measure the noise

Run `bench --clients 8` ten times. Work out the mean TTFT p95 and its 95% interval with `confidence_interval`. Then repeat while another program keeps your processor busy.

**Done when:** you can state the smallest difference between two server settings that ten runs on your machine could reveal.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Throughput rises while users suffer | Compare 16 and 48 clients in the demo | Good answers are counted, not only tokens |
| One long prompt freezes everybody | `load --chunk 0` | A token budget per step, with decodes first |
| The cache fills in the middle of an answer | `load --clients 48 --blocks 400` | The newest request is evicted and recomputed |
| A request can never fit | `load --blocks 200` | It is refused on arrival and counted |
| A broken stream looks like a quick answer | Remove the `[DONE]` check in `loopback.py` | A stream without an end marker is a failure |
| The client queues and the server gets the blame | Set `max_connections=1` in `benchmark` | The connection pool matches the concurrency |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-20-llm` also runs every command above and compares the demo with the saved output.

The simulator leaves out a lot: the way step time grows with the length of the cache, tokenization, network time, several GPUs, quantization and speculative decoding. The speeds in `profile.json` are invented. Treat the shape of each curve as the lesson, and measure the values.

## Stretch challenges

- Fit the three step costs in `profile.json` to timings from a server you run. Report how far the simulator is from reality at a load you didn't use for fitting.
- Split prefill and decode onto two simulated GPUs, with a transfer cost for the cache.
- Add a priority class and show that low-priority requests still finish.
- Let clients give up after ten seconds. Decide what their abandoned work should cost.

## Optional integrations

**A vLLM server you already run.** It exposes an OpenAI-compatible streaming endpoint, so you'd change the path, the request body and the parsing of `data:` lines in `loopback.py`. In vLLM, `max_num_seqs`, `max_num_batched_tokens` and `gpu_memory_utilization` play the roles of `max_sequences`, `chunk` and `kv_blocks`. This project includes no vLLM adapter and hasn't been tested against vLLM. A rented GPU is billed by the hour even when idle, and your prompts go to that machine.

## References

- [Efficient Memory Management for Large Language Model Serving with PagedAttention](https://arxiv.org/abs/2309.06180), the paper behind the block table
- [vLLM: optimization and tuning](https://docs.vllm.ai/en/latest/configuration/optimization.html) on preemption and chunked prefill
- [Orca: a distributed serving system for transformer-based models](https://www.usenix.org/conference/osdi22/presentation/yu) on scheduling per iteration
- [HTTPX resource limits](https://www.python-httpx.org/advanced/resource-limits/) for the benchmark client
- AIMLJourney: [Continuous batching](https://aimljourney.com/read/w20-continuous-batching) and [Benchmarking with concurrent clients](https://aimljourney.com/read/w20-concurrent-benchmark-clients)
