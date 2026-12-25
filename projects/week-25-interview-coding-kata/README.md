# Week 25: Coding kata with AI-system themes

**Level:** advanced · **Time:** 8 to 14 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

You've designed systems for years, and then an interviewer asks you to merge sorted lists in 25 minutes. The knowledge is there but the reflexes have gone. Most practice sites offer abstract puzzles, hidden tests and a red cross with no explanation.

These nine problems come from work you'll recognise: packing passages into a context, merging results from search shards, spotting two agents that call each other forever, sharing a cache between threads. You get a starter file, a clock and a checker that shows you the exact input you got wrong.

## What you will learn

| Topic | Problems | What you'll be able to do |
| --- | --- | --- |
| Graphs | `build_order`, `find_cycle` | Order work by dependency and name a loop |
| Heaps | `merge_top_k`, `schedule` | Read only what you need, and pick the next job cheaply |
| Dynamic programming | `pack_context`, `edit_script` | Build a table and walk back through it |
| Sliding window | `longest_window` | Turn nested loops into one pass |
| Low-level design | `ttl_cache`, `rate_limiter` | Write small classes that keep their promises under threads |

Read `starter/` for the problem statements. Leave `w25_coding_kata/solutions/` and `wrong/` closed until you've tried.

## Architecture

```mermaid
flowchart LR
  starter[starter/<br>nine empty answers] -->|start| mine[.runs/practice/<br>your answers and clock]
  mine -->|check| process[separate process<br>with a time limit]
  process --> checks[checks.py<br>growing random inputs]
  oracles[oracles.py<br>slow, obvious answers] --> checks
  checks --> outcome[passed, or the input<br>that broke it]
  solutions[solutions/<br>reference answers] --> process
  wrong[wrong/<br>eleven realistic mistakes] --> checks
```

A checker is only useful if it fails for bad code. So the project judges three folders with the same checks: starters should be "not started", reference answers should pass, and every file in `wrong/` should be caught.

## Design decisions and trade-offs

**Compare with a slow oracle.** An oracle here is a second answer that's too slow to use and too simple to get wrong. For the packing problem it tries every combination. It lets the checker use hundreds of random inputs without anybody writing down expected results. Where many answers are valid, as in `build_order`, the check tests properties: every step appears once and after the steps it needs.

**Start tiny and grow.** Property-testing libraries such as Hypothesis find a failing input and then shrink it. This runner has no shrinker. It tries small inputs first, so the first failure is usually readable. Hypothesis does it better, and the tests in `tests/` use it. I kept the runner plain so you can read all of it.

**Count reads, not seconds.** `merge_top_k` has a trap: reading every shard fully gives the right answer. The checker passes in iterators that count reads, and allows at most `k` plus one per shard. Counts don't depend on how busy your machine is.

**Force the unlucky thread switch.** Two threads rarely switch between neighbouring lines, so unlocked code can pass a normal test for months. The checker uses keys that sleep for a millisecond whenever they're hashed, which opens the gap wide. That can show a race. It can't prove there is none, so you still have to reason about the lock.

**Run your answer in another process.** An endless loop in the same process would hang the checker. The other process gets 20 seconds and is then stopped. This is a time limit, not a security sandbox: don't run answers from people you don't trust.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-25-interview-coding-kata
```

## Run it

```bash
uv run python -m w25_coding_kata demo
```

The full output is in [expected/demo.txt](expected/demo.txt), and it contains spoilers about common mistakes. Here is what a caught mistake looks like:

```text
pack_context, greedy                failed on input 73
    input   passages=[(6, 9), (5, 8)], budget=8
    result  value 8, the best is 9
```

The greedy version takes the passage with the best value per token first. That's the second one, worth 8, and then the first no longer fits. Taking the first alone was worth 9.

I wrote the wrong answers, so catching eleven of eleven shows that the checks work on mistakes I thought of. Task 5 asks you for one I didn't.

Start your first problem:

```bash
uv run python -m w25_coding_kata start longest_window
uv run python -m w25_coding_kata check --problem longest_window
```

`start` copies the starter to `.runs/practice/` and notes the time. It never overwrites your work. `check` exits with code 1 until your answer passes. Use `--folder` to work somewhere else. You can also check the references and an untouched folder:

```bash
uv run python -m w25_coding_kata check --folder w25_coding_kata/solutions --seconds 60
uv run python -m w25_coding_kata check --folder starter --seconds 60
```

## Your tasks

### 1. Solve the seven algorithm problems

Before you type, say the approach and its cost out loud. When the time target passes, note how far you got and carry on. The targets are my estimate of a comfortable interview pace, not measured from real candidates.

**Done when:** all seven pass, and for each you've written one line with the time used, the cost in big-O terms and the first input that caught you out.

### 2. Build the cache and the limiter

Solve `ttl_cache` and `rate_limiter`. Write the class's promises as comments first, for example "never holds more than capacity entries".

**Done when:** both pass, and removing your lock makes the last input fail for each of them.

### 3. Measure what the table costs

Predict how the running time of `pack_context` changes if you double the budget, and if you double the number of passages. Then time the reference with `timeit` for budgets of 1,000, 2,000, 4,000 and 8,000 tokens.

**Done when:** you have the four medians next to your prediction, plus the memory used by the table at 8,000 according to `tracemalloc`.

### 4. Cut the memory

`pack_context` keeps one row per passage so that it can walk back. Rewrite it with one row of values and a compact record of choices, such as one integer per passage used as a bitmap.

**Done when:** your version passes the check and `tracemalloc` shows a lower peak than the reference for 120 passages and a budget of 8,000.

### 5. Beat the checker

Write a wrong answer that passes. Look for inputs the checks never create: large values, empty strings, repeated names, a clock that goes backwards.

**Done when:** you have a wrong file that passes today, a new input in `checks.py` that catches it, and the reference still passing.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The test passes for wrong code | Remove the exact-limit inputs and run the off-by-one answer | `wrong/` proves that each check can fail |
| The right answer costs far too much | Judge `merge_top_k__reads_everything.py` | Reads are counted, not guessed |
| A deep graph crashes a recursive answer | Write `find_cycle` recursively | A chain of 5,000 agents is one of the inputs |
| Two threads both take the last token | Judge `rate_limiter__no_lock.py` | Slow keys widen the gap between read and write |
| A burst passes at each side of a reset | Judge `rate_limiter__fixed_window.py` | The limiter is compared with a second-by-second model |
| An answer never stops | Write `while True: pass` | The separate process is stopped after the limit |

To judge a single file directly, call `judge(PROBLEMS["schedule"], path)` from `runner.py`.

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-25-interview` runs the tests, every command above and the comparison with the saved output. If you add a wrong answer or an input, the demo changes on purpose, so add `--update` and read the difference.

## Stretch challenges

- Give the scheduler ageing, so that a low-priority job can't wait forever. Write the oracle first.
- Add a job queue as a third design problem, with leases: a job goes back in the queue if its worker disappears.
- Replace the growing inputs with Hypothesis strategies and compare the counterexamples it finds.
- Extend `edit_script` to compare whole lines first and words inside changed lines second.
- Solve one problem with somebody watching. Talking while coding is a separate skill.

## Optional integrations

None needed. If you ask a coding model for a review, ask for a failing input instead of a verdict, then run it here. A hosted model charges per token and receives the code you paste.

## References

- [heapq](https://docs.python.org/3/library/heapq.html), including notes on priority queues
- [graphlib.TopologicalSorter](https://docs.python.org/3/library/graphlib.html), the standard library's version of `build_order`
- [threading.Lock](https://docs.python.org/3/library/threading.html#lock-objects)
- [difflib](https://docs.python.org/3/library/difflib.html), which looks for readable differences and not always the fewest
- [Hypothesis documentation](https://hypothesis.readthedocs.io/en/latest/)
- AIMLJourney: [DSA for interviews](https://aimljourney.com/read/w25-dsa-for-interviews) and [low-level design](https://aimljourney.com/read/w25-low-level-design)
