# Week 27: Find out why a streaming AI server is slow

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else. No GPU and no model.

## The problem

A team runs a small Python service in front of a language model. Alone at a desk it feels instant. With forty requests a second, the first word takes half a second and words arrive in clumps. The GPU isn't even busy. Somebody suggests a bigger one.

The cause is often in the Python code around the model: a document parsed on the event loop, a growing text sent again with every token, or work that carries on for people who closed the tab. You can't see any of these in an average.

You'll load a real local server, measure it the way inference servers are measured, and prove each fix with a count that doesn't depend on your machine's mood.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Load and latency | Measure time to first token and time per token at a fixed arrival rate | `load.py` |
| Event loop blocking | Find work that stops every other request | `engine.py`, `proofs.py` |
| Quadratic copying | Spot it from how a count grows | `engine.py`, `proofs.py` |
| Cancellation | Stop the thread or engine step, not just the waiting task | `engine.py`, `proofs.py` |
| Latency budgets | Share out a target and see the whole as a waterfall | `budget.py` |
| Hosting choice | Compare a managed price with your own GPUs | `hosting.py` |

## Architecture

```mermaid
flowchart LR
  load[load.py<br>requests on a schedule] -->|HTTP on this machine| server[server.py<br>separate process]
  server --> prepare[prepare<br>worker thread, or the loop]
  prepare --> queue[waiting requests]
  queue --> engine[engine.py<br>one step, one token each]
  engine --> writer[Writer<br>JSON events]
  writer -->|stream| load
  server --> stats["/stats<br>CPU, memory, counts"]
  stats --> load
```

The engine has no model in it. It hashes 2 MB blocks, which keeps a core busy and releases Python's global lock, the way native inference code does. The batching is real: each step gives every active request one token, new requests join between steps, and finished ones leave. That's the idea behind continuous batching in vLLM. Left out are GPU memory, the key-value cache, preemption and anything about the quality of an answer.

## Design decisions and trade-offs

**Two words first.** Time to first token (TTFT) is how long somebody looks at nothing. Time per output token (TPOT) is the pace after that. They have different causes, so one number for both hides the problem.

**Open loop.** Requests start on a schedule, whether or not earlier ones have finished. A closed loop, where each client waits for its answer first, slows down together with the server and makes overload look mild. TTFT here counts from the scheduled time, so a late start is part of the result.

**Counts prove, timings convince.** Timings change with your laptop's temperature. The number of work units done on the event loop is the same everywhere, so that's what the demo prints and the tests check. The `measure` command then shows whether anybody would notice.

**A process of its own.** The load generator and the server don't share a core or a global lock. They do share the machine, so at high rates the generator itself becomes part of what you measure.

**Cooperative stopping.** Cancelling an asyncio task that awaits a thread makes the task say "cancelled" while the thread carries on. Python has no safe way to stop a thread from outside. The work must look at a flag. The engine checks between steps, so at most about one step is wasted. For work that never checks, you need a separate process that you can end.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-27-inference-performance-lab
```

## Run it

```bash
uv run python -m w27_perf_lab demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The proof for copying looks like this:

```text
  tokens         100       200       400       800   per doubling
  before      35,787   146,687   608,487 2,492,087   x4.1
  after        1,992     4,092     8,292    16,692   x2.0
```

Twice the tokens, four times the bytes: that's quadratic growth. Sections 4 and 5 of the demo are models built on invented numbers, and they say so.

Now measure for real:

```bash
uv run python -m w27_perf_lab measure --rates 5,15,40
uv run python -m w27_perf_lab measure --fault blocking --rates 5,15,40
```

One run on an Apple laptop, with 30 requests per rate, gave these results at 40 requests a second:

| Version | TTFT p50 | TTFT p95 | TPOT p50 |
| --- | --- | --- | --- |
| Fixed | 42 ms | 53 ms | 7.2 ms |
| Blocking the loop | 347 ms | 500 ms | 15.8 ms |

At 5 requests a second, the medians were only 10 ms apart. That's why a bug like this survives a demo. Your numbers will differ, and thirty requests are too few for a trustworthy p95.

The copying fault did not slow anything I could measure this way, not even with 400 tokens per answer. On a loopback connection, bytes are nearly free. It shows up in memory and on a real network:

```bash
uv run python -m w27_perf_lab memory --tokens 1000
uv run python -m w27_perf_lab cancel
uv run python -m w27_perf_lab hosting --per-day 500000 --gpu-hour 2
```

`cancel` reads 5 tokens of 400 and hangs up. On my machine the careless server made 395 tokens for nobody, and the fixed one made one.

## Your tasks

### 1. Find the knee

Predict the rate at which TTFT p95 starts to climb steeply. Then run `measure` with at least six rates and 100 requests each. Compare the rate with completed requests per second in the `done/s` column.

**Done when:** you have a table or chart, the rate where the climb begins, and one sentence on what ran out.

### 2. Catch it with a profiler

Run the server with `--fault blocking` under a sampling profiler, or record the stack of the loop's thread every 5 ms using `sys._current_frames()`. Compare it with the fixed server.

**Done when:** you can show the share of samples in which the event loop's thread was inside `burn`, for both versions.

### 3. Add a deadline

Give `/generate` a parameter with the milliseconds the caller is still willing to wait. Refuse a request at once if the queue makes that impossible, and drop one whose deadline passes while it waits.

**Done when:** a test shows an expired request making zero tokens, and `measure` at an overload rate shows a better TTFT p95 for the requests you accept, along with the share you refused.

### 4. Choose a batch size

Measure `max_batch` of 1, 4, 8 and 16 at 40 requests a second. Write your prediction for TTFT, TPOT and requests completed before each run.

**Done when:** you have the four rows and can explain which users gain and which lose from a larger batch.

### 5. Rebuild the budget from your own data

Replace the assumptions in `STAGES` with measurements from a service you know, or from this server for the last two stages. Find the stage where 50 ms saved helps the p95 most.

**Done when:** every stage has a source next to it, and your answer comes from changing one stage at a time in the simulation.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Parsing on the loop freezes all streams | `measure --fault blocking` | Work runs in a thread, and a test counts units on the loop |
| Each event repeats the whole text | `memory`, demo section 2 | Events carry only the new part |
| A cancelled job keeps running | Demo section 3 | The worker looks at a flag between steps |
| Tokens are made for people who left | `cancel` | The stream's `finally` marks the request as gone |
| Stage p95s are added up and called the total | Demo section 4 | The simulation adds up whole requests |
| GPUs are priced as if always busy | Demo section 5 | Peak, spare and usage are separate numbers |
| Python code holds the global lock in a thread | Replace the hash with a pure Python loop | Nothing here. Use a process instead |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-27` runs the tests, every command above and the comparison with the saved output. One test starts the real server, sends load and hangs up in the middle of an answer. No test checks a duration in milliseconds, because that would fail on a slow machine for no good reason.

## Stretch challenges

- Prefill and decoding share a step here, so one long prompt delays everybody. Split long prompts into pieces and measure TPOT p95.
- Add goodput: the requests per second that meet both a TTFT and a TPOT limit.
- Stop the server with SIGTERM while requests are running, and finish them before exiting.
- Point `load.py` at a real inference server you are allowed to test, and change `one` to read its event format.

## Optional integrations

**py-spy** is a sampling profiler that looks at a running Python process from outside. It's free and open source, and isn't installed here. Once you've installed it, `py-spy top --pid <pid>` shows live samples and `py-spy record -o profile.svg --pid <pid>` writes a flame graph. On macOS it needs `sudo`. I haven't run it as part of this project. A dump can show function names and file paths, so read it before you share it.

Load testing a hosted model costs money for every token, and the provider's terms or rate limits may rule it out. Check both first.

## References

- [asyncio: running blocking code](https://docs.python.org/3/library/asyncio-dev.html#running-blocking-code)
- [tracemalloc](https://docs.python.org/3/library/tracemalloc.html)
- [resource usage](https://docs.python.org/3/library/resource.html)
- [vLLM documentation](https://docs.vllm.ai/en/latest/) for a real engine and its benchmark tools
- [py-spy](https://github.com/benfred/py-spy)
- AIMLJourney: [inference benchmarking](https://aimljourney.com/read/w27-inference-benchmarking) and [worker cancellation](https://aimljourney.com/read/w27-worker-cancellation)
